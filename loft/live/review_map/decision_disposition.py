"""decision_disposition."""

from __future__ import annotations

from typing import Any

from loft.live.review_map.decision_bases import DecisionBases
from loft.live.review_map.mapped_decision import MappedDecision


# lucidlint: ignore record-shape the basis wire the review records
def decision_disposition(decision: str, basis: dict[str, Any] | None = None) -> MappedDecision:
    """The target decision and its basis for one old review decision."""
    if decision == "estimated":
        return MappedDecision("attested", _with_basis(DecisionBases.RECOLLECTED, basis))
    if decision == "attested":
        return MappedDecision("attested", _with_basis(DecisionBases.KNOWN, basis))
    return MappedDecision(decision, dict(basis) if basis else None)


# lucidlint: ignore record-shape the decision basis wire the migration writes
def _with_basis(assigned: dict[str, str], basis: dict[str, Any] | None) -> dict[str, Any]:
    """The assigned basis/confidence plus the reviewer's own words beside it."""
    out: dict[str, Any] = dict(assigned)
    for key, value in (basis or {}).items():
        out.setdefault(key, value)
    return out
