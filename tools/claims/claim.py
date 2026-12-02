"""The claim — one thing a document or the family says the archive might
hold, and the walk that resolves it.

A claim carries the assertion, the evidence that makes it exist, and its
answers. Every claim travels the same phases — identity, disposition,
population — and ``next_question()`` asks only the first unanswered one:
the flow's one rule is that a question already answered is never asked
again. A claim whose answers arrived with the family's own first-hand words
is constructed at the phase those words already reached (INGEST-PLAN slice
2), so the walk skips straight past them.

The surface walks identity and disposition; population is the later slice
(``details`` is its output). ``next_question`` already names it so the
phase machine has one owner.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Literal, cast

from tools.claims.assertion import Assertion
from tools.claims.claim_questions import ClaimQuestions
from tools.claims.detail import Detail
from tools.claims.disposition import Disposition
from tools.claims.evidence import Evidence
from tools.claims.identification import Identification

ClaimPhase = Literal["identity", "disposition", "population", "closed"]

CLAIM_PHASES = frozenset({"identity", "disposition", "population", "closed"})


@dataclass(frozen=True)
class Claim:
    """One claim, its evidence, and how far the conversation has taken it."""

    id: str
    assertion: Assertion
    source: Evidence
    phase: ClaimPhase = "identity"
    identification: Identification | None = None
    disposition: Disposition | None = None
    details: tuple[Detail, ...] | None = None

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("a claim needs an id")
        if self.phase not in CLAIM_PHASES:
            raise ValueError(f"unknown claim phase: {self.phase!r}")
        answered = self.identification is not None
        decided = self.disposition is not None
        populated = self.details is not None
        match self.phase:
            case "identity" if answered or decided or populated:
                raise ValueError(f"claim {self.id} is at identity but carries answers")
            case "disposition" if not answered or decided or populated:
                raise ValueError(f"claim {self.id} is at disposition without its identity answer")
            case "population" if not answered or not decided or populated:
                raise ValueError(f"claim {self.id} is at population without its disposition")
            case "closed" if not answered or not decided or not populated:
                raise ValueError(f"claim {self.id} is closed without its answers")

    @property
    def subject_name(self) -> str:
        """The name the family meets in the question."""
        return self.assertion.subject.name if self.assertion.subject is not None else "this"

    def next_question(self) -> str | None:
        """The first unanswered phase's question — None when the claim is
        closed. A phase already answered is never asked again."""
        questions = self.questions()
        match self.phase:
            case "identity":
                return questions.identity
            case "disposition":
                return questions.disposition
            case "population":
                return questions.population
            case "closed":
                return None

    def questions(self) -> ClaimQuestions:
        """Every phase's question, for a surface that renders the walk's copy
        from the model instead of re-wording it."""
        return ClaimQuestions(
            identity=self._identity_question(),
            disposition=self._disposition_question(),
            population=self._population_question(),
        )

    def answered(self, identification: Identification) -> Claim:
        """The family's identity answer — the claim moves to disposition."""
        if self.phase != "identity":
            raise ValueError(f"claim {self.id} is not at its identity question")
        return replace(self, identification=identification, phase="disposition")

    def decided(self, disposition: Disposition) -> Claim:
        """The family's disposition. A recorded claim moves to population; a
        claim left for later, or excluded, closes with nothing to fill."""
        if self.phase != "disposition":
            raise ValueError(f"claim {self.id} is not at its disposition question")
        if disposition.records_the_subject():
            return replace(self, disposition=disposition, phase="population")
        return replace(self, disposition=disposition, phase="closed", details=())

    def populated(self, details: tuple[Detail, ...]) -> Claim:
        """The family's memories — the claim's page is filled and it closes."""
        if self.phase != "population":
            raise ValueError(f"claim {self.id} is not at its population question")
        return replace(self, details=tuple(details), phase="closed")

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Claim:
        """The claim a wire record states."""
        identification = raw.get("identification")
        disposition = raw.get("disposition")
        details = raw.get("details")
        phase = str(raw.get("phase", "identity"))
        if phase not in CLAIM_PHASES:
            raise ValueError(f"unknown claim phase: {phase!r}")
        if details is not None and not isinstance(details, list):
            raise ValueError("a claim's details must be a list")
        return cls(
            id=str(raw.get("id", "")).strip(),
            assertion=Assertion.from_dict(raw.get("assertion") or {}),
            source=Evidence.from_dict(raw.get("source") or {}),
            phase=cast(ClaimPhase, phase),
            identification=Identification.from_dict(identification) if isinstance(identification, dict) else None,
            disposition=Disposition.from_dict(disposition) if isinstance(disposition, dict) else None,
            details=tuple(Detail.from_dict(entry) for entry in details) if details is not None else None,
        )

    def to_dict(self) -> dict[str, Any]:
        """The claim as its wire record — the questions ride beside the
        answers so a surface never re-words the walk's copy."""
        out: dict[str, Any] = {
            "id": self.id,
            "assertion": self.assertion.to_dict(),
            "source": self.source.to_dict(),
            "phase": self.phase,
            "identification": self.identification.to_dict() if self.identification is not None else None,
            "disposition": self.disposition.to_dict() if self.disposition is not None else None,
            "details": [detail.to_dict() for detail in self.details] if self.details is not None else None,
        }
        out["questions"] = self.questions().to_dict()
        return out

    def _identity_question(self) -> str:
        """Who or what the subject is — the kind's own question."""
        subject = self.assertion.subject
        if subject is None:
            return "What happened?" if self.assertion.kind == "event" else "What is this?"
        if subject.kind == "place":
            return f"What is {subject.name}?"
        if subject.kind == "event":
            return "What happened?"
        return f"Who is {subject.name}?"

    def _disposition_question(self) -> str:
        """Whether the claim should be recorded, with the evidence beside it —
        the document's own words, never the machine's."""
        quote = self.source.quote.strip()
        if not quote:
            return f"Should {self.subject_name} be recorded?"
        source = "The document says" if self.source.kind == "document" else "You said"
        return f"Should {self.subject_name} be recorded? {source}: “{quote}”"

    def _population_question(self) -> str:
        """What the family remembers about the subject — the page-filling
        phase."""
        return f"What do you remember about {self.subject_name}?"
