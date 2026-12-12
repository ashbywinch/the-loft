"""DocumentFacts — one record for a document's facts, and one wire shape.

The fixture is shared with the app's own date tests: the archive's forms are
the same rule on both sides, so the two cannot drift.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.document_facts import DocumentFacts
from tools.dated_fact import viable_date

FIXTURE = json.loads((Path(__file__).parent.parent / "document" / "fixtures" / "dates.json").read_text())


def test_the_shared_fixture_pins_the_archive_date_forms() -> None:
    for value in FIXTURE["valid"]:
        assert viable_date(value), value
    for value in FIXTURE["invalid"]:
        assert not viable_date(value), value


def test_the_wire_is_one_object_and_the_flat_keys_still_parse() -> None:
    facts = DocumentFacts.from_wire({"facts": FIXTURE["facts"]})
    assert facts.to_wire() == FIXTURE["facts"]
    # an outbox entry written before the nested shape still reads
    assert DocumentFacts.from_wire(FIXTURE["facts"]).to_wire() == FIXTURE["facts"]


def test_validate_names_what_the_item_cannot_do_without() -> None:
    with pytest.raises(ValueError, match="needs a title"):
        DocumentFacts(title="", date="1962", date_precision="year").validate()
    with pytest.raises(ValueError, match="needs a date"):
        DocumentFacts(title="A letter", date="", date_precision="year").validate()
    with pytest.raises(ValueError, match="not a real year"):
        DocumentFacts(title="A letter", date="1963-13", date_precision="year").validate()
    with pytest.raises(ValueError, match="date_precision"):
        DocumentFacts(title="A letter", date="1963", date_precision="sometimes").validate()


def test_a_precision_cannot_claim_finer_than_its_date() -> None:
    with pytest.raises(ValueError, match="cannot prove"):
        DocumentFacts(title="A letter", date="1963", date_precision="month").validate()
    # the qualifiers accept any granularity: "about 1963" is a year
    DocumentFacts(title="A letter", date="1963", date_precision="approx").validate()


def test_the_confirmation_round_trips_its_facts_to_the_boundary_record() -> None:
    """The journey that had a seam missing: the payload's facts reach the
    boundary record the drafts payload serves back to the review."""
    from pipeline.api.confirmation_request import ConfirmationRequest
    from pipeline.boundary import Boundary

    payload = {
        "batch_id": "adopt-0001",
        "doc_index": 1,
        "pages": ["p1.jpg"],
        "status": "confirmed",
        "text": "Chère Maman.",
        "confirmed_at": "2026-12-12T13:35:03Z",
        "facts": FIXTURE["facts"],
    }
    request = ConfirmationRequest.from_dict(payload)
    assert request.facts.to_wire() == FIXTURE["facts"]
    boundary = Boundary.from_dict(payload)
    boundary.reviewed("confirmed")
    assert boundary.to_dict()["title"] == FIXTURE["facts"]["title"]
    assert boundary.to_dict()["date"] == FIXTURE["facts"]["date"]
    assert boundary.to_dict()["date_precision"] == FIXTURE["facts"]["date_precision"]
