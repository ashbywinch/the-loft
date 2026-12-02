"""One document's open claims — the stage-8 review's queue.

Each ref the identification pass proposed becomes a claim: the entity
exists, the document's own sentence naming it is the evidence, and neither
identity nor disposition is answered yet (the machine's proposal is not the
family's word). Claims the review has already settled are not seeded: the
walk resumes at the first mention still proposed.

Design: `docs/PLAN/INGEST-PLAN.md` slice 1.
"""

from __future__ import annotations

from pipeline.identify.document_records import DocumentRecords
from pipeline.identify.surfacing import surfacing_quote
from tools.claims import Assertion, Claim, ClaimQueue, EntityRef, Evidence
from tools.claims.entity_ref import EntityKind
from tools.records import Item, Person, Place


class DocumentClaims:
    """The claims one agreed document's proposed mentions raise."""

    def __init__(self, *, item: Item, records: DocumentRecords, text: str) -> None:
        self._item: Item = item
        self._records: DocumentRecords = records
        self._text: str = text

    def read(self) -> ClaimQueue:
        """The document's open claims, in the mentions' reading order."""
        claims: list[Claim] = []
        for ref in self._item.people_refs:
            if ref.status != "proposed":
                continue
            person = next((candidate for candidate in self._records.people if candidate.id == ref.id), None)
            claims.append(self._claim("person", ref.id, person))
        for ref in self._item.place_refs:
            if ref.status != "proposed":
                continue
            place = next((candidate for candidate in self._records.places if candidate.id == ref.id), None)
            claims.append(self._claim("place", ref.id, place))
        return ClaimQueue().seeded(tuple(claims))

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
