"""The claims one document's proposed mentions raise — stage 8's queue."""

from __future__ import annotations

from loft.pipeline.identify import DocumentClaims, DocumentRecords
from loft.records.records import Item, Person, Place


def _item(**refs: object) -> Item:
    """An agreed document naming a person and a place, one ref each."""
    fields: dict[str, object] = {
        "id": "doc-1971-05-01",
        "type": "document",
        "title": "A letter from Aria",
        "date": "1971-05-01",
        "date_precision": "exact",
        "status": "catalogued",
        "assets": [],
        "people": [{"id": "p-aria", "status": "proposed"}],
        "places": [{"id": "pl-mallowfield", "status": "proposed"}],
        "themes": [],
    }
    fields.update(refs)
    return Item.from_dict(fields)


TEXT = "From: Aria & Jack Barlow\n\nWe came down to Mallowfield again this summer."

ARIA = Person.from_dict(
    {
        "id": "p-aria",
        "name": "Aria Barlow",
        "aliases": ["Aria"],
        "status": "proposed",
        "basis": {"text": "From: Aria & Jack Barlow", "by": "the document", "when": "1971-05-01"},
    }
)
MALLOWFIELD = Place.from_dict(
    {
        "id": "pl-mallowfield",
        "name": "Mallowfield",
        "status": "proposed",
        "basis": {"text": "We came down to Mallowfield again this summer.", "by": "the document", "when": "1971-05-01"},
    }
)


def _claims(item: Item, people: tuple[Person, ...] = (ARIA,), places: tuple[Place, ...] = (MALLOWFIELD,)):
    return DocumentClaims(item=item, records=DocumentRecords(people=people, places=places), text=TEXT).read()


def test_every_proposed_mention_becomes_an_identity_first_claim() -> None:
    claims = _claims(_item()).claims
    assert [claim.id for claim in claims] == ["doc-1971-05-01:person:p-aria", "doc-1971-05-01:place:pl-mallowfield"]
    assert all(claim.phase == "identity" for claim in claims)
    assert claims[0].next_question() == "Who is Aria Barlow?"
    assert claims[1].next_question() == "What is Mallowfield?"


def test_the_claims_evidence_is_the_documents_own_sentence() -> None:
    claims = _claims(_item()).claims
    assert claims[0].source.quote == "From: Aria & Jack Barlow"
    assert claims[1].source.quote == "We came down to Mallowfield again this summer."
    assert claims[0].source.kind == "document"
    assert claims[0].source.item_id == "doc-1971-05-01"


def test_a_settled_mention_is_not_claimed_again() -> None:
    item = _item(
        people=[{"id": "p-aria", "status": "confirmed"}],
        places=[{"id": "pl-mallowfield", "status": "proposed"}],
    )
    assert [claim.id for claim in _claims(item).claims] == ["doc-1971-05-01:place:pl-mallowfield"]


def test_a_mention_without_its_record_still_gets_its_claim() -> None:
    claims = _claims(_item(), people=()).claims
    assert claims[0].subject_name == "p-aria"
    assert claims[0].source.quote == ""
