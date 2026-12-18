"""decision_disposition."""

from __future__ import annotations

from loft.live.review_map.decision_bases import DecisionBases
from loft.live.review_map.mapped_basis import MappedBasis
from loft.live.review_map.mapped_decision import MappedDecision
from loft.records.decision_basis import DecisionBasis


def decision_disposition(decision: str, basis: DecisionBasis | None = None) -> MappedDecision:
    """The target decision and its basis for one old review decision."""
    if decision == "estimated":
        return MappedDecision("attested", _with_basis(DecisionBases.RECOLLECTED, basis))
    if decision == "attested":
        return MappedDecision("attested", _with_basis(DecisionBases.KNOWN, basis))
    return MappedDecision(decision, _words_of(basis))


def _with_basis(assigned: MappedBasis, basis: DecisionBasis | None) -> MappedBasis:
    """The assigned basis/confidence plus the reviewer's own words beside it."""
    words = basis or DecisionBasis()
    return MappedBasis(
        basis=assigned.basis,
        confidence=assigned.confidence,
        text=words.text,
        by=words.by,
        when=words.when,
        note=words.note,
    )


def _words_of(basis: DecisionBasis | None) -> MappedBasis | None:
    """The reviewer's words alone, for a decision that assigns no basis."""
    if basis is None:
        return None
    return MappedBasis(text=basis.text, by=basis.by, when=basis.when, note=basis.note)
