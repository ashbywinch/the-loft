"""The archive records one document's refs name — the identification pass's
answer in record form, so the review surface and the claim builder read the
same two lists.
"""

from __future__ import annotations

from dataclasses import dataclass

from loft.records.records import Person, Place


@dataclass(frozen=True)
class DocumentRecords:
    """The records a document's people and place refs name."""

    people: tuple[Person, ...] = ()
    places: tuple[Place, ...] = ()
