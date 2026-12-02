"""The claim — one thing a document or the family says the archive might
hold, and the walk that resolves it.

A claim carries the assertion, the evidence that makes it exist, and its
answers. The phase is not stored: it is what the answers say has been reached
— identity, then disposition, then population, then closed. So an invalid
phase is unrepresentable, and ``next_question()`` asks only the current
phase's question: the flow's one rule is that a question already answered is
never asked again. A claim whose answers arrived with the family's own
first-hand words is constructed with those answers (INGEST-PLAN slice 2), so
the walk skips straight past them.

The surface walks identity and disposition; population is the later slice
(``details`` is its output). ``next_question`` already names it so the phase
machine has one owner.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Literal

from tools.claims.assertion import Assertion
from tools.claims.claim_questions import ClaimQuestions
from tools.claims.detail import Detail
from tools.claims.disposition import Disposition
from tools.claims.evidence import Evidence
from tools.claims.identification import Identification

ClaimPhase = Literal["identity", "disposition", "population", "closed"]


@dataclass(frozen=True)
class Claim:
    """One claim, its evidence, and the answers the conversation has reached."""

    id: str
    assertion: Assertion
    source: Evidence
    identification: Identification | None = None
    disposition: Disposition | None = None
    details: tuple[Detail, ...] | None = None

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise ValueError("a claim needs an id")
        if self.disposition is not None and self.identification is None:
            raise ValueError("a claim's disposition needs its identity answer")
        if self.details is not None and self.disposition is None:
            raise ValueError("a claim's details need its disposition")
        if self.details and self.disposition is not None and not self.disposition.records_the_subject():
            raise ValueError("only a recorded claim carries details")

    @property
    def phase(self) -> ClaimPhase:
        """The phase the answers have reached — the one place it is decided."""
        if self.identification is None:
            return "identity"
        if self.disposition is None:
            return "disposition"
        if self.details is None:
            return "population"
        return "closed"

    @property
    def subject_name(self) -> str:
        """The name the family meets in the question."""
        return self.assertion.subject.name if self.assertion.subject is not None else "this"

    def next_question(self) -> str | None:
        """The current phase's question — None when the claim is closed. A
        phase already answered is never asked again."""
        questions = self.questions()
        if self.phase == "identity":
            return questions.identity
        if self.phase == "disposition":
            return questions.disposition
        if self.phase == "population":
            return questions.population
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
        return replace(self, identification=identification)

    def decided(self, disposition: Disposition) -> Claim:
        """The family's disposition. A recorded claim moves to population; a
        claim left for later, or excluded, closes for this walk with nothing
        to fill — the archive's proposed ref remains the resumption point."""
        if self.phase != "disposition":
            raise ValueError(f"claim {self.id} is not at its disposition question")
        if disposition.records_the_subject():
            return replace(self, disposition=disposition)
        return replace(self, disposition=disposition, details=())

    def populated(self, details: tuple[Detail, ...]) -> Claim:
        """The family's memories — the claim's page is filled and it closes."""
        if self.phase != "population":
            raise ValueError(f"claim {self.id} is not at its population question")
        return replace(self, details=tuple(details))

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Claim:
        """The claim a wire record states — the phase is derived from the
        answers, so the wire's phase is not read back."""
        identification = raw.get("identification")
        disposition = raw.get("disposition")
        details = raw.get("details")
        if details is not None and not isinstance(details, list):
            raise ValueError("a claim's details must be a list")
        return cls(
            id=str(raw.get("id", "")).strip(),
            assertion=Assertion.from_dict(raw.get("assertion") or {}),
            source=Evidence.from_dict(raw.get("source") or {}),
            identification=Identification.from_dict(identification) if isinstance(identification, dict) else None,
            disposition=Disposition.from_dict(disposition) if isinstance(disposition, dict) else None,
            details=tuple(Detail.from_dict(entry) for entry in details) if details is not None else None,
        )

    def to_dict(self) -> dict[str, Any]:
        """The claim as its wire record — the questions ride beside the
        answers so a surface never re-words the walk's copy. The phase is not
        written: it is derived from the answers, and a second copy could only
        drift."""
        out: dict[str, Any] = {
            "id": self.id,
            "assertion": self.assertion.to_dict(),
            "source": self.source.to_dict(),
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
