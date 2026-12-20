"""The shared prompt text reaches both engines from one JSON pair.

The loader's malformed-file and missing-placeholder guards are exercised at
their one implementation home in ``worker/tests/prompt_text.test.ts``; this
side checks that the bridge and the Python prompt API expose those same texts.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

import pytest

from loft.pipeline.review import review_prompt
from loft.pipeline.shared_engine import EngineBridgeError, SharedEngine


def _json(relative: str) -> dict[str, str]:
    root = Path(__file__).resolve().parent.parent
    return json.loads((root / relative).read_text(encoding="utf-8"))


def test_the_bridge_exposes_every_shared_prompt_field() -> None:
    texts = SharedEngine.run("prompt_texts")
    assert texts["review"] == _json("worker/src/review/prompt_text.json")
    assert texts["identify"] == _json("worker/src/identify/identifier_prompt.json")


def test_review_and_identify_prompts_come_from_the_shared_texts() -> None:
    review = _json("worker/src/review/prompt_text.json")
    identify = _json("worker/src/identify/identifier_prompt.json")
    prompt = review_prompt()
    assert prompt.system == review["system"]
    assert prompt.verdict == review["verdict"]
    info = SharedEngine.run("review_prompt")
    assert info["tools"] == review["tools"]
    assert info["decisions"] == review["decisions"]
    assert SharedEngine.run("identifier_prompt")["system"] == identify["system"]


def test_the_shared_engine_missing_bundle_fails_loudly(tmp_path: Path) -> None:
    class MissingBridge(SharedEngine):
        BRIDGE = tmp_path / "missing.js"

    with pytest.raises(EngineBridgeError, match="missing"):
        MissingBridge.run("prompt_texts")


def test_the_shared_engine_missing_node_fails_loudly(tmp_path: Path) -> None:
    class MissingNode(SharedEngine):
        NODE = str(tmp_path / "missing-node")

    with pytest.raises(EngineBridgeError, match="could not start the shared engine"):
        MissingNode.run("prompt_texts")


def test_the_shared_engine_rejects_malformed_messages(tmp_path: Path) -> None:
    def script(source: str) -> Path:
        path = tmp_path / "bridge.mjs"
        path.write_text(source, encoding="utf-8")
        return path

    class TempBridge(SharedEngine):
        BRIDGE = tmp_path / "bridge.mjs"

    cases = (
        ("process.stdin.once('data', () => process.stdout.write('not-json\\n'));", "invalid JSON"),
        ("process.stdin.once('data', () => process.stdout.write('[]\\n'));", "non-object message"),
        ("process.stdin.once('data', () => process.stdout.write('{\"type\":\"bogus\"}\\n'));", "unknown message"),
        ("process.stdin.once('data', () => process.exit(0));", "exited without a result"),
    )
    for source, expected in cases:
        TempBridge.BRIDGE = script(source)
        with pytest.raises(EngineBridgeError, match=expected):
            TempBridge.run("prompt_texts")


def test_the_shared_engine_requires_a_model_transport_for_model_work() -> None:
    payload = {
        "text": "Grandma said so.",
        "person": {"id": "p-walter", "name": "Walter Whitlock"},
        "who": "Alex",
        "facts": {"people": [], "items": [], "relationships": []},
    }
    with pytest.raises(EngineBridgeError, match="needs the Python model transport"):
        SharedEngine.run("investigate", payload)


def test_the_shared_engine_times_out_a_silent_bridge(tmp_path: Path) -> None:
    class SilentBridge(SharedEngine):
        BRIDGE = tmp_path / "silent.mjs"
        READ_TIMEOUT_SECONDS = 0.05

    SilentBridge.BRIDGE.write_text("process.stdin.resume();\n", encoding="utf-8")
    with pytest.raises(EngineBridgeError, match="did not answer within"):
        SilentBridge.run("prompt_texts")


def test_the_shared_engine_reuses_one_bridge_process(tmp_path: Path) -> None:
    path = tmp_path / "counting.mjs"
    path.write_text(
        "import { createInterface } from 'node:readline';\n"
        "const rl = createInterface({ input: process.stdin });\n"
        "let count = 0;\n"
        "rl.on('line', () => {\n"
        "  count += 1;\n"
        "  process.stdout.write(JSON.stringify({ type: 'result', result: count }) + '\\n');\n"
        "});\n",
        encoding="utf-8",
    )

    class CountingBridge(SharedEngine):
        BRIDGE = path

    try:
        assert CountingBridge.run("prompt_texts") == 1
        assert CountingBridge.run("prompt_texts") == 2
    finally:
        CountingBridge.close()


def test_closing_a_stuck_bridge_kills_it(tmp_path: Path) -> None:
    path = tmp_path / "stuck.mjs"
    path.write_text(
        "import { createInterface } from 'node:readline';\n"
        "const rl = createInterface({ input: process.stdin });\n"
        "setInterval(() => {}, 1000);\n"
        "rl.on('line', () => {\n"
        "  process.stdout.write(JSON.stringify({ type: 'result', result: 'ok' }) + '\\n');\n"
        "});\n",
        encoding="utf-8",
    )

    class StuckBridge(SharedEngine):
        BRIDGE = path
        CLOSE_TIMEOUT_SECONDS = 0.05

        @classmethod
        def current_process(cls) -> Any:
            return cls._session().process

    assert StuckBridge.run("prompt_texts") == "ok"
    process = StuckBridge.current_process()
    StuckBridge.close()
    assert process.poll() is not None


def test_a_worker_thread_closes_its_bridge_on_exit(tmp_path: Path) -> None:
    pid_path = tmp_path / "bridge.pid"
    path = tmp_path / "threaded.mjs"
    path.write_text(
        "import { writeFileSync } from 'node:fs';\n"
        "import { createInterface } from 'node:readline';\n"
        f"writeFileSync({json.dumps(str(pid_path))}, String(process.pid));\n"
        "const rl = createInterface({ input: process.stdin });\n"
        "rl.on('line', () => {\n"
        "  process.stdout.write(JSON.stringify({ type: 'result', result: 'ok' }) + '\\n');\n"
        "});\n",
        encoding="utf-8",
    )

    class ThreadBridge(SharedEngine):
        BRIDGE = path

    results: list[object] = []

    def worker() -> None:
        results.append(ThreadBridge.run("prompt_texts"))

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
    assert results == ["ok"]
    pid = int(pid_path.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
