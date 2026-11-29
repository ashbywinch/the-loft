"""decision_disposition."""

from __future__ import annotations

from typing import Any

from loft.live.review_map.decision_bases import DecisionBases
from loft.live.review_map.mapped_decision import MappedDecision
from loft.live.review_map.with_basis import with_basis


# lucidlint: ignore record-shape the basis wire the review records
def decision_disposition(decision: str, basis: dict[str, Any] | None = None) -> MappedDecision:
    """The target decision and its basis for one old review decision."""
    if decision == "estimated":
        return MappedDecision("attested", with_basis(DecisionBases.RECOLLECTED, basis))
    if decision == "attested":
        return MappedDecision("attested", with_basis(DecisionBases.KNOWN, basis))
    return MappedDecision(decision, dict(basis) if basis else None)
