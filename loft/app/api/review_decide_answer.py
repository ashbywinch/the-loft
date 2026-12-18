"""The /api/review/decide answer for a recorded decision.

The person's record after the decision (None when a duplicate delete found
them already gone), the confirmation words the family saw — rendered, shown
verbatim and recorded verbatim — and the accurate remaining count: the
client's projection is stale until reload, so the count comes from the
server's post-decision truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.records.decision_basis import DecisionBasis


def confirmation_message(name: str, decision: str, basis: DecisionBasis | None) -> str:
    """The assistant's rendered confirmation — the receipt the family sees,
    in the genealogist's voice, naming the consequence (fact / guess / left for
    later / delete)."""
    if decision == "attested":
        return f"Done — {name} joins the tree as a fact."
    if decision == "estimated":
        text = (basis.text if basis else "") or "a guess"
        return f"Done — I've recorded {name} as a guess: '{text}'."
    if decision == "delete":
        return f"Done — {name} is not recorded after all."
    return f"{name} stays out of the tree for now — we can pick it up later."


@dataclass(frozen=True)
class ReviewDecideAnswer:
    """The decide route's answer: the decided person and the walk's state."""

    person: dict[str, Any] | None
    message: str
    pending: int
    ok: bool = True
