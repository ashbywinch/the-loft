"""The verdict one review turn states: relevance, contradiction, confidence,
findings and the next question.

The engine logic lives once in ``worker/src/review``; this record keeps the
Python wire shape the server, tests and evidence reports use.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from loft.pipeline.review.contradiction import Contradiction
from loft.pipeline.review.finding import Finding
from loft.pipeline.review.trace_step import TraceStep
from loft.pipeline.shared_engine import EngineBridgeError, SharedEngine
from loft.records.records import Message


@dataclass(frozen=True)
class VerdictBridgeInput:
    """The verdict wire and optional context for a shared-engine call."""

    verdict: dict[str, Any]
    system: str = ""
    text: str = ""


@dataclass(frozen=True)
class ReviewVerdict:
    """One review turn's verdict — the answers, findings and next question."""

    relevant: str = ""
    contradiction: Contradiction = field(default_factory=Contradiction)
    confidence: str = ""
    note: str = ""
    findings: tuple[Finding, ...] = ()
    question: str = ""
    raw: str = ""
    trace: tuple[TraceStep, ...] = ()
    prompt: str = ""
    final_prompt: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def rendered(self) -> str:
        """The assistant's rendered words, from the shared engine."""
        try:
            result = SharedEngine.run("verdict_rendered", VerdictBridgeInput(verdict=self.to_dict()))
        except EngineBridgeError as error:
            raise RuntimeError(error.message) from error
        if not isinstance(result, str):
            raise RuntimeError("the shared engine returned no rendered verdict")
        return result

    def evidence(self, *, system: str = "") -> str:
        """The prompt, answer and trace evidence, from the shared engine."""
        try:
            result = SharedEngine.run("verdict_evidence", VerdictBridgeInput(verdict=self.to_dict(), system=system))
        except EngineBridgeError as error:
            raise RuntimeError(error.message) from error
        if not isinstance(result, str):
            raise RuntimeError("the shared engine returned no evidence")
        return result

    def to_message(self, text: str) -> Message:
        """The assistant transcript turn, from the shared engine."""
        try:
            result = SharedEngine.run("verdict_message", VerdictBridgeInput(verdict=self.to_dict(), text=text))
        except EngineBridgeError as error:
            raise RuntimeError(error.message) from error
        if not isinstance(result, dict):
            raise RuntimeError("the shared engine returned no verdict message")
        return Message.from_dict(result)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ReviewVerdict:
        """The typed verdict from the shared engine's normalized wire."""
        try:
            result = SharedEngine.run("verdict_from_dict", {"verdict": raw})
        except EngineBridgeError as error:
            raise RuntimeError(error.message) from error
        if not isinstance(result, Mapping):
            raise RuntimeError("the shared engine returned no verdict record")
        return cls.from_normalized(result)

    @classmethod
    def from_normalized(cls, result: Mapping[str, Any]) -> ReviewVerdict:
        """The typed verdict from a verdict the shared engine already normalized."""
        contradiction = result.get("contradiction")
        raw_findings = result.get("findings")
        raw_trace = result.get("trace")
        extra = result.get("extra")
        contradiction_map = contradiction if isinstance(contradiction, Mapping) else {}
        findings = [
            Finding(text=str(entry.get("text", "")), item_id=str(entry.get("item_id") or "") or None)
            for entry in (raw_findings if isinstance(raw_findings, list) else [])
            if isinstance(entry, Mapping)
        ]
        trace = [
            TraceStep(
                model=str(step.get("model", "")),
                reasoning=str(step.get("reasoning", "")),
                tool=str(step.get("tool", "")),
                args=dict(step.get("args") or {}) if isinstance(step.get("args"), Mapping) else {},
                result=step.get("result"),
            )
            for step in (raw_trace if isinstance(raw_trace, list) else [])
            if isinstance(step, Mapping)
        ]
        return cls(
            relevant=str(result.get("relevant", "")),
            contradiction=Contradiction(
                found=str(contradiction_map.get("found", "")),
                detail=str(contradiction_map.get("detail", "")),
            ),
            confidence=str(result.get("confidence", "")),
            note=str(result.get("note", "")),
            findings=tuple(findings),
            question=str(result.get("question", "")),
            raw=str(result.get("raw", "")),
            trace=tuple(trace),
            prompt=str(result.get("prompt", "")),
            final_prompt=str(result.get("final_prompt", "")),
            extra=dict(extra) if isinstance(extra, Mapping) else {},
        )

    def to_dict(self) -> dict[str, Any]:
        """The verdict as its wire record."""
        out: dict[str, Any] = {
            "relevant": self.relevant,
            "contradiction": self.contradiction.to_dict(),
            "confidence": self.confidence,
            "note": self.note,
            "findings": [finding.to_dict() for finding in self.findings],
            "question": self.question,
            "raw": self.raw,
            "trace": [step.to_dict() for step in self.trace],
            "prompt": self.prompt,
            "final_prompt": self.final_prompt,
        }
        out.update(self.extra)
        return out
