"""One document's open claims, delegated to the shared TS identification engine."""

from __future__ import annotations

from dataclasses import dataclass

from loft.pipeline.identify.document_records import DocumentRecords
from loft.pipeline.shared_engine import EngineBridgeError, SharedEngine
from loft.records.records import Item
from loft.review.claim import Claim
from loft.review.queue import ClaimQueue


@dataclass(frozen=True)
class DocumentClaimsInput:
    """One document's claims request: item refs, typed records and text."""

    item: Item
    records: DocumentRecords
    text: str


class DocumentClaims:
    """The claims one agreed document's proposed mentions raise."""

    def __init__(self, *, item: Item, records: DocumentRecords, text: str) -> None:
        self._item: Item = item
        self._records: DocumentRecords = records
        self._text: str = text

    def read(self) -> ClaimQueue:
        """The document's open claims, from the shared engine."""
        try:
            raw = SharedEngine.run(
                "document_claims",
                DocumentClaimsInput(item=self._item, records=self._records, text=self._text),
            )
        except EngineBridgeError as error:
            raise RuntimeError(error.message) from error
        if not isinstance(raw, list):
            raise RuntimeError("the shared engine returned no document claims")
        claims = tuple(Claim.from_dict(entry) for entry in raw if isinstance(entry, dict))
        return ClaimQueue(claims=claims)


def document_claims(*, item: Item, records: DocumentRecords, text: str) -> ClaimQueue:
    """The module's face over `DocumentClaims`, matching `identify()`'s shape."""
    return DocumentClaims(item=item, records=records, text=text).read()
