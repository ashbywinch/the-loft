"""The Python side of the shared TS engine bridge.

The review and identification engine lives once in ``worker/src``. The Worker
runs it directly; the laptop service runs the same modules through this small
Node bridge, so there is no second Python copy to keep in parity. The bridge
supplies the Python model transport as a callback for the engine's chat calls.
"""

from __future__ import annotations

import contextlib
import dataclasses
import json
import select
import subprocess
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pipeline.model.ai_client import AIClientError
from tools.memory import ElicitationError


class EngineBridgeError(RuntimeError):
    """A failed shared-engine operation, carrying the engine's error kind."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind: str = kind
        self.message: str = message


@dataclasses.dataclass(frozen=True)
class EngineRequest:
    """One bridge request: the operation, its input and transport mode."""

    op: str
    input: Any
    transport: str


@dataclasses.dataclass(frozen=True)
class BridgeEvent:
    """One line from the TS engine: a model call, its result or its error."""

    kind: str
    system: str = ""
    user: str = ""
    with_options: bool = False
    reasoning: bool = False
    result: Any = None
    error_kind: str = "bridge"
    message: str = ""

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> BridgeEvent:
        return cls(
            kind=str(raw.get("type") or ""),
            system=str(raw.get("system") or ""),
            user=str(raw.get("user") or ""),
            with_options=bool(raw.get("with_options")),
            reasoning=bool(raw.get("reasoning")),
            result=raw.get("result"),
            error_kind=str(raw.get("kind") or "bridge"),
            message=str(raw.get("message") or ""),
        )


@dataclasses.dataclass(frozen=True)
class ModelReply:
    """A model-transport answer sent back to the engine."""

    type: str = "reply"
    content: str = ""
    reasoning: str = ""


@dataclasses.dataclass(frozen=True)
class ModelFailure:
    """A model-transport failure sent back to the engine."""

    type: str = "error"
    message: str = ""


class SharedEngine:
    """Run one operation on the bundled TS engine, proxying model calls."""

    BRIDGE: Path = Path(__file__).resolve().parent.parent / "worker" / "dist" / "engine_bridge.js"
    NODE: str = "node"
    READ_TIMEOUT_SECONDS: float = 30.0

    @classmethod
    def wire(cls, value: Any) -> Any:
        """Convert Python records to the JSON values the bridge expects."""
        if isinstance(value, Mapping):
            return {str(key): cls.wire(entry) for key, entry in value.items()}
        if isinstance(value, (list, tuple)):
            return [cls.wire(entry) for entry in value]
        if hasattr(value, "to_dict") and callable(value.to_dict):
            return cls.wire(value.to_dict())
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return {field.name: cls.wire(getattr(value, field.name)) for field in dataclasses.fields(value)}
        return value

    @classmethod
    def run(cls, operation: str, payload: Any = None, *, client: Any | None = None) -> Any:
        """Execute one engine operation and return its JSON result."""
        if not cls.BRIDGE.is_file():
            raise EngineBridgeError(
                "bridge",
                f"the shared engine bundle is missing at {cls.BRIDGE} — run `make app-build`",
            )
        request = EngineRequest(
            op=operation,
            input=cls.wire(payload),
            transport="callback" if client is not None else "none",
        )
        try:
            process = subprocess.Popen(
                [cls.NODE, str(cls.BRIDGE)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
        except OSError as exc:
            raise EngineBridgeError("bridge", f"could not start the shared engine: {exc}") from exc
        assert process.stdin is not None and process.stdout is not None
        stderr_chunks: list[str] = []

        def drain_stderr() -> None:
            if process.stderr is not None:
                stderr_chunks.append(process.stderr.read())

        drain = threading.Thread(target=drain_stderr, daemon=True)
        drain.start()
        try:
            process.stdin.write(json.dumps(cls.wire(request), ensure_ascii=False, default=str) + "\n")
            process.stdin.flush()
            while True:
                ready, _, _ = select.select([process.stdout], [], [], cls.READ_TIMEOUT_SECONDS)
                if not ready:
                    process.kill()
                    raise EngineBridgeError(
                        "bridge",
                        f"the shared engine did not answer within {cls.READ_TIMEOUT_SECONDS:g}s",
                    )
                raw = process.stdout.readline()
                if not raw:
                    process.wait()
                    drain.join(timeout=1)
                    stderr = "".join(stderr_chunks).strip()[:400]
                    raise EngineBridgeError(
                        "bridge",
                        "the shared engine exited without a result" + (f": {stderr}" if stderr else ""),
                    )
                try:
                    parsed = json.loads(raw)
                except json.JSONDecodeError as exc:
                    process.kill()
                    raise EngineBridgeError("bridge", f"the shared engine sent invalid JSON: {exc}") from exc
                if not isinstance(parsed, Mapping):
                    process.kill()
                    raise EngineBridgeError("bridge", "the shared engine sent a non-object message")
                event = BridgeEvent.from_mapping(parsed)
                if event.kind == "chat":
                    reply = cls._model_reply(client, event)
                    process.stdin.write(json.dumps(cls.wire(reply), ensure_ascii=False) + "\n")
                    process.stdin.flush()
                    continue
                if event.kind == "result":
                    return event.result
                if event.kind == "error":
                    raise EngineBridgeError(event.error_kind, event.message)
                raise EngineBridgeError("bridge", f"the shared engine sent an unknown message: {event.kind!r}")
        finally:
            with contextlib.suppress(OSError):
                process.stdin.close()
            process.wait()
            drain.join(timeout=1)

    @staticmethod
    def _model_reply(client: Any, event: BridgeEvent) -> ModelReply | ModelFailure:
        if client is None:
            return ModelFailure(message="this operation needs a model transport")
        try:
            if event.with_options:
                content = client.chat(event.system, event.user, reasoning=event.reasoning)
            else:
                content = client.chat(event.system, event.user)
        except (AIClientError, ElicitationError) as exc:
            return ModelFailure(message=str(exc))
        reasoning = getattr(client, "last_reasoning", "")
        return ModelReply(content=str(content), reasoning="" if reasoning is None else str(reasoning))
