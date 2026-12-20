"""The review engine facade over the shared TS implementation.

The engine — prompts, read-only tools, the investigation loop, verdict
handling, and the rendered messages — lives once in ``worker/src/review``.
This module keeps the Python API the server and tests use while delegating
every behavior to that shared engine through the Node bridge.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Protocol

from loft.archive.memory import ElicitationError
from loft.pipeline.review.item_hit import ItemHit
from loft.pipeline.review.person_hit import PersonHit
from loft.pipeline.review.person_summary import PersonSummary
from loft.pipeline.review.tool_error import ToolError
from loft.pipeline.review.tool_note import ToolNote
from loft.pipeline.review.trace_step import TraceStep
from loft.pipeline.review.verdict import ReviewVerdict
from loft.pipeline.shared_engine import EngineBridgeError, SharedEngine
from loft.records.decision_basis import DecisionBasis
from loft.records.records import Message, Person, ReviewContext

logger = logging.getLogger(__name__)

ToolHit = PersonHit | PersonSummary | ItemHit
ToolEntry = ToolHit | dict[str, Any]
ToolResult = ToolError | ToolNote | ToolHit | list[ToolEntry]


class DeliberatingClient(Protocol):
    """The model seam the investigation needs: the chat call, plus the
    deliberation the last reply carried."""

    @property
    def last_reasoning(self) -> str: ...

    def chat(self, system: str, user: str, *, reasoning: bool = False) -> str: ...


@dataclass(frozen=True)
class ReviewPrompt:
    """The investigator's static prompt and the verdict schema."""

    system: str
    verdict: str


@dataclass(frozen=True)
class InvestigateInput:
    """The investigation call: reviewer, claim, facts and conversation."""

    text: str
    person: Person
    who: str
    facts: ReviewContext
    history: list[Message]


@dataclass(frozen=True)
class ToolCallInput:
    """One tool call's arguments and the facts the harness reads."""

    tool: str
    args: Any
    facts: ReviewContext


@dataclass(frozen=True)
class LedgerInput:
    """The facts-ledger request: a trace and its truncation limit."""

    trace: tuple[TraceStep, ...]
    limit: int


@dataclass(frozen=True)
class SteerInput:
    """The off-topic steer request: the person and the topic note."""

    person: Person
    note: str


@dataclass(frozen=True)
class ConfirmationInput:
    """The confirmation message request: name, decision and basis."""

    name: str
    decision: str
    basis: DecisionBasis | None


@dataclass(frozen=True)
class ReviewMessageInput:
    """The rendered assistant message request: verdict and person."""

    verdict: ReviewVerdict
    person: Person


def _call(operation: str, payload: Any = None, *, client: Any | None = None) -> Any:
    try:
        return SharedEngine.run(operation, payload, client=client)
    except EngineBridgeError as error:
        if error.kind in ("review", "json", "bridge"):
            raise ElicitationError(error.message) from error
        raise


def review_prompt() -> ReviewPrompt:
    """The shared investigator prompt and verdict schema."""
    result = _call("review_prompt")
    if not isinstance(result, dict):
        raise ElicitationError("the shared engine returned no review prompt")
    return ReviewPrompt(system=str(result.get("system", "")), verdict=str(result.get("verdict", "")))


# lucidlint: ignore long-param-list the investigation's inputs are the test/eval and server signature
def investigate(
    client: DeliberatingClient,
    *,
    text: str,
    person: Person,
    who: str,
    facts: ReviewContext,
    history: tuple[Message, ...] = (),
) -> ReviewVerdict:
    """Run the shared investigation loop with the Python client as transport."""
    result = _call(
        "investigate",
        InvestigateInput(text=text, person=person, who=who, facts=facts, history=list(history)),
        client=client,
    )
    if not isinstance(result, dict):
        raise ElicitationError("the shared engine returned no verdict")
    warnings = result.get("warnings")
    if isinstance(warnings, list):
        for warning in warnings:
            logger.warning(str(warning))
    raw_verdict = result.get("verdict")
    if not isinstance(raw_verdict, dict):
        raise ElicitationError("the shared engine returned no verdict")
    return ReviewVerdict.from_normalized(raw_verdict)


def _tool_result(tool: str, raw: Any) -> ToolResult:
    if isinstance(raw, dict):
        if "error" in raw:
            return ToolError.from_dict(raw)
        if "note" in raw:
            return ToolNote.from_dict(raw)
        if tool == "person":
            return PersonSummary.from_dict(raw)
        raise RuntimeError(f"the shared engine returned an unexpected {tool} result: {raw!r}")
    if isinstance(raw, list):
        entries: list[dict[str, Any]] = [entry for entry in raw if isinstance(entry, dict)]
        if tool == "search_people":
            return [PersonHit.from_dict(entry) for entry in entries]
        if tool in ("attested", "search_items"):
            return [ItemHit.from_dict(entry) for entry in entries]
        edges: list[ToolEntry] = []
        edges.extend(entries)
        return edges
    raise RuntimeError(f"the shared engine returned an unexpected {tool} result: {raw!r}")


def run_tool(tool: str, args: Any | None, facts: ReviewContext) -> ToolResult:
    """One read-only tool call through the shared engine's harness."""
    raw = SharedEngine.run("run_tool", ToolCallInput(tool=tool, args=args, facts=facts))
    return _tool_result(tool, raw)


def facts_ledger(trace: tuple[TraceStep, ...], limit: int = 400) -> str:
    """The facts ledger rendered by the shared engine."""
    result = SharedEngine.run("facts_ledger", LedgerInput(trace=trace, limit=limit))
    if not isinstance(result, str):
        raise ElicitationError("the shared engine returned no facts ledger")
    return result


def steer_message(person: Person, note: str) -> str:
    """The off-topic steer rendered by the shared engine."""
    result = SharedEngine.run("steer_message", SteerInput(person=person, note=note))
    if not isinstance(result, str):
        raise ElicitationError("the shared engine returned no steer message")
    return result


def confirmation_message(name: str, decision: str, basis: DecisionBasis | None) -> str:
    """The confirmation receipt rendered by the shared engine."""
    result = SharedEngine.run("confirmation_message", ConfirmationInput(name=name, decision=decision, basis=basis))
    if not isinstance(result, str):
        raise ElicitationError("the shared engine returned no confirmation message")
    return result


def review_message(result: ReviewVerdict, person: Person) -> str:
    """The assistant's line for this verdict, rendered by the shared engine."""
    message = SharedEngine.run("review_message", ReviewMessageInput(verdict=result, person=person))
    if not isinstance(message, str):
        raise ElicitationError("the shared engine returned no review message")
    return message
