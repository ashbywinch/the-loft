"""One document's open claims — the stage-8 review's queue.

Each ref the identification pass proposed becomes a claim: the entity
exists, the document's own line naming it is the evidence, and neither
identity nor disposition is answered yet (the machine's proposal is not the
family's word). Claims the review has already settled are not seeded: the
walk resumes at the first mention still proposed.

Design: `docs/PLAN/INGEST-PLAN.md` slice 1.
"""

from __future__ import annotations

from loft.pipeline.identify.document_records import DocumentRecords
from loft.pipeline.identify.surfacing import surfacing_quote
from loft.records.records import Item, Person, Place
from loft.records.ref import Ref
from loft.review.assertion import Assertion
from loft.review.claim import Claim
from loft.review.entity_ref import EntityKind, EntityRef
from loft.review.evidence import Evidence
from loft.review.queue import ClaimQueue


class DocumentClaims:
    """The claims one agreed document's proposed mentions raise."""

    def __init__(self, *, item: Item, records: DocumentRecords, text: str) -> None:
        self._item: Item = item
        self._records: DocumentRecords = records
        self._text: str = text

    def read(self) -> ClaimQueue:
        """The document's open claims, in the mentions' reading order."""
        claims = [
            *self._claims("person", self._item.people_refs, self._records.people),
            *self._claims("place", self._item.place_refs, self._records.places),
        ]
        return ClaimQueue().seeded(tuple(claims))

    def _claims(
        self,
        kind: EntityKind,
        refs: tuple[Ref, ...],
        records: tuple[Person | Place, ...],
    ) -> list[Claim]:
        """One existence claim per proposed ref of one kind."""
        return [
            self._claim(kind, ref.id, next((record for record in records if record.id == ref.id), None))
            for ref in refs
            if ref.status == "proposed"
        ]

    def _claim(self, kind: EntityKind, record_id: str, record: Person | Place | None) -> Claim:
        """One existence claim, with the document's line that names it."""
        name = record.name if record is not None else record_id
        names = (name, *record.aliases) if record is not None else (record_id,)
        hint = str((record.basis or {}).get("text", "")) if record is not None else ""
        return Claim(
            id=f"{self._item.id}:{kind}:{record_id}",
            assertion=Assertion(kind="existence", subject=EntityRef(kind=kind, id=record_id, name=name)),
            source=Evidence(kind="document", item_id=self._item.id, quote=surfacing_quote(self._text, names, hint)),
        )


def document_claims(*, item: Item, records: DocumentRecords, text: str) -> ClaimQueue:
    """The module's face over `DocumentClaims`, matching `identify()`'s
    shape: the route builds the review's queue from the pass's answer."""
    return DocumentClaims(item=item, records=records, text=text).read()
