"""The real-model memory evals as pytest tests (user: "name all the flows
that the tests do… and have a fixture that caches the results of running the
flow. Then the individual tests can remain independent and not be aware that
they share flow outputs. They just verify the output against their
condition").

The review and identify evals live with the Worker engine under
``worker/evals/`` and run through ``make evals`` (vitest). The memory evals
read the archive's projection and carry ``archive`` like the data checks,
running locally in ``make verify`` and skipping in CI, whose checkout has no
archive. They are skipped by default (``addopts -m 'not eval and not archive'``,
so ``make test`` never runs them) and selected per suite with the framework's
machinery: ``-m eval_memory`` one suite, ``-k "..."`` one flow, and
``make eval-changed`` selects ``(eval or archive) and (…)`` so a change to
the memory module still runs the memory evals. Each flow runs ONCE — the
session fixtures cache the outputs — and the condition tests verify one
condition against the cached output, unaware they share the runs. A failure
is a failure to fix, never a re-run (testing-standards: evals are never
flaky).

The transcription-fidelity eval was removed — the transcription backend
is the vision model, not the local HTR path (user).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

import loft.evals.eval_memory as memory_evals
from loft.archive.assessment import Assessment
from loft.archive.memory import Assessor, Knowledge
from loft.pipeline.model.ai_client import AIClient, AIClientError

# The eval runs' conversations — prompts, every model answer, the reasoning each
# carried, and the tool calls' results. Written for EVERY flow (a failure's
# cause is only visible in the run that produced it) and uploaded by CI, so a
# red eval is diagnosed from the run, never re-run to see (testing-standards).
EVAL_RUN_DIR = Path(os.environ.get("EVAL_RUN_DIR", "eval-runs"))


def save_run(name: str, payload: dict[str, Any], conversation: str, directory: Path | None = None) -> None:
    """Keep one flow's run: its wire record and its whole conversation."""
    target = EVAL_RUN_DIR if directory is None else directory
    target.mkdir(parents=True, exist_ok=True)
    slug = "".join(char if char.isalnum() else "-" for char in name.lower()).strip("-")
    (target / f"{slug}.json").write_text(
        json.dumps({**payload, "conversation": conversation}, indent=1, ensure_ascii=False), encoding="utf-8"
    )


@pytest.fixture(scope="session")
def client() -> AIClient:
    try:
        # fresh: the gateway caches a completion by request body, so a cached
        # eval answers the previous run's question and measures nothing
        return AIClient(max_tokens=Assessor.ASSESS_MAX_TOKENS, fresh=True)
    except AIClientError as e:
        # fail loudly, never a silent skip: an eval that cannot run must say
        # so — a skip would green a suite that never ran
        pytest.fail(f"no API key — the eval cannot run: {e}")


@pytest.fixture(scope="session")
def default_knowledge() -> Knowledge:
    return memory_evals.load_projection()


@pytest.fixture(scope="session")
def memory_outputs(client: AIClient, default_knowledge: Knowledge) -> dict[str, Assessment]:
    """Run every memory flow ONCE — the assess stage — and cache the
    outputs; the condition tests share the runs. A `-k` selection still pays
    for all of them (measured: 14 minutes for one flow's assertions), so the
    unit of iteration is the suite's prompt, not the single test. An identical
    repeat run is not served from a cache either (measured: two runs of the
    same requests took 14 and 19 minutes), so a repeat re-samples the model."""
    return {f.name: memory_evals.run_flow(client, f, default_knowledge) for f in memory_evals.MemoryFlow.ALL}


@pytest.mark.eval
@pytest.mark.archive
@pytest.mark.eval_memory
@pytest.mark.skipif(
    not (Path("app/data/people.json")).exists(),
    reason="projection not built — run `loft publish` (the memory evals read the archive's projection)",
)
@pytest.mark.parametrize("flow", memory_evals.MemoryFlow.ALL, ids=lambda f: f.name)
def test_memory_contract(memory_outputs: dict[str, Assessment], flow: memory_evals.MemoryFlow) -> None:
    errors = memory_evals.condition_contract(memory_outputs[flow.name])
    assert not errors, "\n".join(errors)


@pytest.mark.eval
@pytest.mark.archive
@pytest.mark.eval_memory
@pytest.mark.skipif(
    not (Path("app/data/people.json")).exists(),
    reason="projection not built — run `loft publish` (the memory evals read the archive's projection)",
)
@pytest.mark.parametrize("flow", memory_evals.MemoryFlow.ALL, ids=lambda f: f.name)
def test_memory_flow_conditions(memory_outputs: dict[str, Assessment], flow: memory_evals.MemoryFlow) -> None:
    errors = flow.assert_(memory_outputs[flow.name])
    assert not errors, "\n".join(errors)
