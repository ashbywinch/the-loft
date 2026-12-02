"""The family's disposition of a claim — record it as a fact, record it as
their own guess, leave it for later, or exclude it from the record.

The decision vocabulary is the review's, not the record's statuses (the same
rule as ``PeopleTable.resolved``): ``attested`` records a fact, ``estimated``
carries the family's words as its basis, ``pending`` changes nothing and
``excluded`` drops the claim from relevance. "Confirmed" and "proposed" are
statuses, never actions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, cast

from tools.decision_basis import DecisionBasis

DispositionDecision = Literal["attested", "estimated", "pending", "excluded"]

DISPOSITION_DECISIONS = frozenset({"attested", "estimated", "pending", "excluded"})

RECORDED_DECISIONS = frozenset({"attested", "estimated"})


@dataclass(frozen=True)
class Disposition:
    """One claim's disposition, and the family's words when it is a guess."""

    decision: DispositionDecision
    basis: DecisionBasis | None = None

    def __post_init__(self) -> None:
        if self.decision not in DISPOSITION_DECISIONS:
            raise ValueError(f"unknown disposition: {self.decision!r}")
        if self.decision == "estimated" and (self.basis is None or not self.basis.text.strip()):
            raise ValueError("a guess records the family's own words as its basis")

    def records_the_subject(self) -> bool:
        """Does the disposition ask the claim to be populated?"""
        return self.decision in RECORDED_DECISIONS

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Disposition:
        """The disposition a wire record states."""
        decision = str(raw.get("decision", ""))
        if decision not in DISPOSITION_DECISIONS:
            raise ValueError(f"unknown disposition: {decision!r}")
        basis = raw.get("basis")
        return cls(
            decision=cast(DispositionDecision, decision),
            basis=DecisionBasis.from_dict(basis) if isinstance(basis, dict) else None,
        )

    def to_dict(self) -> dict[str, Any]:
        """The disposition as its wire record."""
        return {
            "decision": self.decision,
            "basis": self.basis.to_dict() if self.basis is not None else None,
        }
