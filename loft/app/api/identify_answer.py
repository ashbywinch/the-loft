"""The /api/identify/{item_id} answer: one document's identified entities
and the review's claim queue.

The item as it now stands (its proposed refs), the records those refs name
(existing and freshly proposed), the claims the review walks (one per open
mention, the document's own sentence as evidence), the receipt the family
sees, and how many entities are still waiting — the client's projection is
stale until reload, so the answer carries what the surface has to show.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.records.records import Item, Person, Place
from loft.review.claim import Claim


@dataclass(frozen=True)
class IdentifyAnswer:
    """The identification route's answer: the document, its entities, and
    the review's queue."""

    item: Item
    people: tuple[Person, ...] = ()
    places: tuple[Place, ...] = ()
    claims: tuple[Claim, ...] = ()
    message: str = ""
    pending: int = 0
    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        """The answer as its wire record."""
        return {
            "ok": self.ok,
            "item": self.item.to_dict(),
            "people": [person.to_dict() for person in self.people],
            "places": [place.to_dict() for place in self.places],
            "claims": [claim.to_dict() for claim in self.claims],
            "message": self.message,
            "pending": self.pending,
        }
