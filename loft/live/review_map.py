"""The review migration's decision mapping (TECHSPEC/11 §What maps).

The old review decision vocabulary is `attested`/`estimated`/`pending`/
`delete`. The target's is `attested`/`pending`/`delete`: an old `estimated`
was the reviewer's own recollection, so it becomes `attested` held with
recollection/possible, keeping the reviewer's own words; `attested` keeps its
evidence and is knowledge/certain.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MappedDecision:
    """The live decision and basis an old review decision maps to."""

    decision: str
    basis: dict[str, Any] | None


class DecisionBases:
    """The two basis/confidence pairs the migration assigns."""

    KNOWN: dict[str, str] = {"basis": "knowledge", "confidence": "certain"}
    RECOLLECTED: dict[str, str] = {"basis": "recollection", "confidence": "possible"}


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
