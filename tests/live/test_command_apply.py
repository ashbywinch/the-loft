"""D5 — the command seam: apply twice is a no-op, stale parks, one transaction, replay.

The acceptance cases for the outbox apply live here on the real store (both
SQLite and memory): page ticks and rotation first, then row texts, correction,
story, identity decision, document review and reopen, plus the cursor."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.live.claim_row import ClaimOpening
from loft.live.document_row import DocumentState
from loft.live.outbox import CommandRequest
from loft.live.page_row import PageState
from loft.live.store import LiveStore
from loft.records.records import Item, Person, Place, Session
from loft.records.rows_reading import RowsReading

BATCH = "b1"
PAGE_ID = f"{BATCH}/p1.jpg"
DOC_ID = f"{BATCH}/doc-1"


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _reading() -> RowsReading:
    return RowsReading.from_dict(
        {
            "page": "p1.jpg",
            "width": 600,
            "height": 1600,
            "rotation": 0,
            "revision": 1,
            "lines": [{"index": 0, "text": "one two", "box": [50, 400, 550, 500], "words": []}],
            "words": [
                {"x0": 60, "y0": 420, "x1": 160, "y1": 470, "line": 0, "baseline": 470, "waistline": 420},
            ],
        }
    )


def _item(item_id: str = "story-1", item_type: str = "story") -> Item:
    return Item.from_dict(
        {
            "id": item_id,
            "type": item_type,
            "title": "A story",
            "date": "1960",
            "date_precision": "year",
            "status": "catalogued",
            "assets": [],
            "people": [{"id": "p-pending", "status": "proposed"}],
            "places": [{"id": "pl-home", "status": "proposed"}],
            "themes": [],
        }
    )


def _seed(store: Any) -> None:
    with store.change(actor="import") as change:
        change.people.save(Person.from_dict({"id": "p-aria", "name": "Aria Barlow"}))
        change.people.save(Person.from_dict({"id": "p-pending", "name": "Pending Barlow", "status": "proposed"}))
        change.places.save(Place.from_dict({"id": "pl-home", "name": "Mallowfield"}))
        change.items.save(_item(), content=(), files={})
        change.items.save(
            Item.from_dict(
                {
                    "id": "doc-item",
                    "type": "document",
                    "title": "A letter",
                    "date": "1960",
                    "date_precision": "year",
                    "status": "catalogued",
                    "assets": [],
                    "people": [],
                    "places": [],
                    "themes": [],
                }
            ),
            content=(),
            files={},
        )
        change.pages.save(
            PageState(
                page_id=PAGE_ID,
                image_asset_id=PAGE_ID,
                sha256="page-sha",
                revision=1,
                rotation=0,
                category="writing",
                status="rows_pending",
            ),
            reading=_reading(),
        )
        change.documents.save(
            DocumentState(
                document_id=DOC_ID,
                item_id="doc-item",
                batch_id=BATCH,
                doc_index=1,
                title="A letter",
                date_json=None,
                date=None,
                date2=None,
                date_precision=None,
                status="review",
                greeting=None,
                signoff=None,
                text_sha=None,
                confirmed_at=None,
            ),
            (PAGE_ID,),
        )
        change.claims.open_claim(ClaimOpening("document", DOC_ID, "document", DOC_ID, "disposition", "the letter"))


def _command(command_id: str, kind: str, target_id: str, payload: dict[str, Any], **kw: Any) -> CommandRequest:
    return CommandRequest(
        command_id=command_id,
        actor=kw.get("actor", "p-aria"),
        kind=kind,
        target_id=target_id,
        payload=payload,
        base_version=kw.get("base_version", 1),
    )


def test_an_applied_twice_command_is_a_no_op(store: Any) -> None:
    _seed(store)
    request = _command("cmd-1", "page.ticks", PAGE_ID, {"ticks": [{"ordinal": 1, "checked": True}]})

    first = store.apply_command(request)
    second = store.apply_command(request)

    assert (first.outcome, second.outcome) == ("applied", "applied")
    page = store.pages.require(PAGE_ID)
    assert page.revision == 2
    assert [(c.ordinal, c.reviewer_person_id, c.state) for c in store.pages.checks(PAGE_ID)] == [
        (1, "p-aria", "checked")
    ]
    applied = [event for event in store.events_for("cmd-1", entity_kind="command") if event["event_type"] == "applied"]
    assert len(applied) == 1
    assert len(store.events_for(PAGE_ID, entity_kind="page")) == 2


def test_received_domain_and_applied_share_one_transaction(store: Any) -> None:
    _seed(store)
    store.apply_command(_command("cmd-1", "page.ticks", PAGE_ID, {"ticks": [{"ordinal": 1, "checked": True}]}))

    command_events = store.events_for("cmd-1", entity_kind="command")
    page_events = store.events_for(PAGE_ID, entity_kind="page")
    applied = next(event for event in command_events if event["event_type"] == "applied")
    new_events = [event for event in [*command_events, *page_events] if event["change_id"] == applied["change_id"]]
    assert {event["event_type"] for event in new_events} == {"received", "applied", "superseded"}
    assert len(new_events) == 3


def test_a_crash_rolls_back_the_whole_command_change(store: Any) -> None:
    _seed(store)
    with pytest.raises(RuntimeError), store.change(actor="p-aria", command_id="cmd-crash") as change:
        change.pages.set_checks(PAGE_ID, (), base=1)
        raise RuntimeError("process died mid-apply")

    assert store.pages.require(PAGE_ID).revision == 1
    assert store.events_for("cmd-crash", entity_kind="command") == []
    assert len(store.events_for(PAGE_ID, entity_kind="page")) == 1
    assert store.commands.get("cmd-crash") is None


def test_a_stale_command_parks_and_leaves_the_page(store: Any) -> None:
    _seed(store)
    store.apply_command(_command("cmd-1", "page.ticks", PAGE_ID, {"ticks": [{"ordinal": 1, "checked": True}]}))
    stale = _command("cmd-2", "page.ticks", PAGE_ID, {"ticks": [{"ordinal": 1, "checked": False}]}, base_version=1)

    outcome = store.apply_command(stale)

    assert outcome.outcome == "parked"
    assert "stale" in outcome.reason
    assert store.pages.require(PAGE_ID).revision == 2
    assert [(c.ordinal, c.state) for c in store.pages.checks(PAGE_ID)] == [(1, "checked")]
    parked = store.commands.get("cmd-2")
    assert parked is not None and (parked.outcome, parked.reason) == ("parked", outcome.reason)
    store.rebuild_all()
    assert store.commands.get("cmd-2").outcome == "parked"


def test_rotation_remaps_the_boxes_and_twice_is_a_no_op(store: Any) -> None:
    _seed(store)
    request = _command("cmd-rot", "page.rotation", PAGE_ID, {"rotation": 90})

    outcome = store.apply_command(request)
    duplicate = store.apply_command(request)

    assert (outcome.outcome, duplicate.outcome) == ("applied", "applied")
    page = store.pages.require(PAGE_ID)
    assert (page.rotation, page.revision) == (90, 2)
    reading = store.pages.reading_blob(PAGE_ID)
    assert reading is not None
    assert (reading.width, reading.height, reading.rotation) == (1600, 600, 90)
    assert reading.lines[0]["box"] == [1100, 50, 1200, 550]
    row = store.pages.rows(PAGE_ID)[0]
    assert row.ordinal == 1 and row.box == "[1100, 50, 1200, 550]"
    assert len(store.events_for(PAGE_ID, entity_kind="page")) == 2


def test_a_stale_rotation_parks(store: Any) -> None:
    _seed(store)
    store.apply_command(_command("cmd-rot", "page.rotation", PAGE_ID, {"rotation": 90}))
    outcome = store.apply_command(_command("cmd-rot-2", "page.rotation", PAGE_ID, {"rotation": 180}, base_version=1))
    assert outcome.outcome == "parked"
    assert store.pages.require(PAGE_ID).rotation == 90


def test_row_texts_updates_the_reading_and_rows(store: Any) -> None:
    _seed(store)
    outcome = store.apply_command(_command("cmd-text", "page.row_texts", PAGE_ID, {"texts": {"1": "one two three"}}))
    assert outcome.outcome == "applied"
    assert store.pages.rows(PAGE_ID)[0].text == "one two three"
    assert store.pages.reading_blob(PAGE_ID).lines[0]["text"] == "one two three"


def test_correction_records_the_drawn_lines_blob(store: Any) -> None:
    _seed(store)
    lines = [[[0.05, 0.278], [0.55, 0.278]]]
    outcome = store.apply_command(_command("cmd-corr", "page.correction", PAGE_ID, {"lines": lines}))
    assert outcome.outcome == "applied"
    adjustment = store.pages.adjustment(PAGE_ID)
    assert adjustment is not None
    assert "0.05" in store.content.get(adjustment.sha256).decode("utf-8")
    assert store.pages.require(PAGE_ID).revision == 2


def test_story_save_supersedes_the_item_and_preserves_its_catalog(store: Any) -> None:
    _seed(store)
    outcome = store.apply_command(
        _command("cmd-story", "item.story", "story-1", {"text": "We went to the river."}, base_version=1)
    )
    assert outcome.outcome == "applied"
    item = store.items.require("story-1")
    assert item.version == 2
    assert store.items.content("story-1", "story") == b"We went to the river."
    assert item.raw["assets"] == [{"kind": "story", "file": "story-2.txt", "caption": "The story, verbatim"}]
    record = store.items.asset("story-1/story-2.txt")
    assert record is not None and record.sha256
    store.rebuild_all()
    assert store.items.content("story-1", "story") == b"We went to the river."


def test_identity_attests_the_mention_and_confirms_a_proposed_record(store: Any) -> None:
    _seed(store)
    outcome = store.apply_command(
        _command(
            "cmd-id",
            "identity.decide",
            "story-1",
            {"ref_id": "p-pending", "decision": "attested", "basis": "document", "confidence": "certain"},
            base_version=None,
        )
    )
    assert outcome.outcome == "applied"
    item = store.items.require("story-1")
    assert item.people_refs[0].status == "confirmed"
    person = store.people.require("p-pending")
    assert person.status == "confirmed"
    assert person.basis is not None and person.basis["basis"] == "document"


def test_identity_estimated_records_the_familys_words_and_confirms_the_record(store: Any) -> None:
    _seed(store)
    basis = {"text": "Mum told me so", "by": "Aria", "when": "2026-12-16"}
    outcome = store.apply_command(
        _command(
            "cmd-id-est",
            "identity.decide",
            "story-1",
            {"ref_id": "p-pending", "decision": "estimated", "basis": basis},
            base_version=None,
        )
    )
    assert outcome.outcome == "applied"
    person = store.people.require("p-pending")
    assert person.status == "confirmed"  # estimated is a rendering, not a status
    assert person.basis == {"basis": "recollection", "confidence": "possible", **basis}
    refs = store.items.refs("story-1")
    assert [(ref.ref_id, ref.status) for ref in refs if ref.ref_id == "p-pending"] == [("p-pending", "confirmed")]


def test_identity_delete_removes_the_mention_and_dismisses_an_unreferenced_proposal(store: Any) -> None:
    _seed(store)
    outcome = store.apply_command(
        _command(
            "cmd-id-del",
            "identity.decide",
            "story-1",
            {"ref_id": "p-pending", "decision": "delete", "basis": "document", "confidence": "certain"},
            base_version=None,
        )
    )
    assert outcome.outcome == "applied"
    assert store.items.require("story-1").people_refs == ()
    assert store.people.require("p-pending").status == "rejected"


def test_review_decide_commits_the_person_and_session_decision(store: Any) -> None:
    _seed(store)
    with store.change(actor="import") as change:
        change.reviews.save(
            Session(
                id="import-documents",
                kind="import-review",
                title="The document import",
                status="pending",
                attempts=(),
            )
        )
    outcome = store.apply_command(
        _command(
            "cmd-review",
            "review.decide",
            "p-pending",
            {
                "session_id": "import-documents",
                "person_id": "p-pending",
                "decision": "attested",
                "when": "2026-12-19",
            },
            base_version=None,
        )
    )
    assert outcome.outcome == "applied"
    person = store.people.require("p-pending")
    assert person.status == "confirmed"
    session = store.reviews.session("import-documents")
    assert session is not None
    assert session.status == "reviewed"
    assert session.current is None
    assert session.attempts[-1].decisions[-1].person_id == "p-pending"
    assert session.attempts[-1].decisions[-1].decision == "attested"
    replay = store.apply_command(
        _command(
            "cmd-review",
            "review.decide",
            "p-pending",
            {
                "session_id": "import-documents",
                "person_id": "p-pending",
                "decision": "attested",
                "when": "2026-12-19",
            },
            base_version=None,
        )
    )
    assert replay.outcome == "applied"
    assert len(store.reviews.session("import-documents").attempts[-1].decisions) == 1


def test_review_decide_completes_every_pending_session_when_no_proposal_waits(store: Any) -> None:
    _seed(store)
    with store.change(actor="import") as change:
        for session_id in ("import-documents", "import-second"):
            change.reviews.save(
                Session(
                    id=session_id,
                    kind="import-review",
                    title="The document import",
                    status="pending",
                    attempts=(),
                )
            )
    outcome = store.apply_command(
        _command(
            "cmd-review-two",
            "review.decide",
            "p-pending",
            {
                "session_id": "import-documents",
                "person_id": "p-pending",
                "decision": "attested",
                "when": "2026-12-19",
            },
            base_version=None,
        )
    )
    assert outcome.outcome == "applied"
    first = store.reviews.session("import-documents")
    second = store.reviews.session("import-second")
    assert first is not None and second is not None
    assert first.status == "reviewed" and second.status == "reviewed"
    assert [decision.person_id for decision in first.attempts[-1].decisions] == ["p-pending"]
    assert second.attempts[-1].decisions == ()


def test_review_decide_records_an_estimated_person_with_its_words(store: Any) -> None:
    _seed(store)
    with store.change(actor="import") as change:
        change.reviews.save(
            Session(
                id="import-documents",
                kind="import-review",
                title="The document import",
                status="pending",
                attempts=(),
            )
        )
    basis = {"text": "Mum told me so", "by": "Aria", "when": "2026-12-19"}
    outcome = store.apply_command(
        _command(
            "cmd-review-est",
            "review.decide",
            "p-pending",
            {
                "session_id": "import-documents",
                "person_id": "p-pending",
                "decision": "estimated",
                "basis": basis,
                "when": "2026-12-19",
            },
            base_version=None,
        )
    )
    assert outcome.outcome == "applied"
    person = store.people.require("p-pending")
    assert person.status == "confirmed"
    assert person.basis == {"basis": "recollection", "confidence": "possible", **basis}
    session = store.reviews.session("import-documents")
    assert session is not None and session.attempts[-1].decisions[-1].decision == "estimated"


def test_document_review_confirms_and_resolves_its_claim(store: Any) -> None:
    _seed(store)
    outcome = store.apply_command(
        _command("cmd-doc", "document.review", DOC_ID, {"outcome": "confirmed"}, base_version=None)
    )
    assert outcome.outcome == "applied"
    document = store.documents.require(DOC_ID)
    assert document.status == "confirmed" and document.confirmed_at is not None
    assert store.claims.open_for("document", DOC_ID) is None


def test_document_review_deferred_and_reopen(store: Any) -> None:
    _seed(store)
    deferred = store.apply_command(
        _command("cmd-defer", "document.review", DOC_ID, {"outcome": "deferred", "note": "later"}, base_version=None)
    )
    assert deferred.outcome == "applied"
    assert store.documents.require(DOC_ID).status == "review"
    assert store.claims.open_for("document", DOC_ID) is not None

    reopened = store.apply_command(_command("cmd-reopen", "document.reopen", DOC_ID, {}, base_version=None))
    assert reopened.outcome == "applied"
    assert len(store.claims.for_origin("document", DOC_ID)) == 1


def test_document_reopen_creates_a_new_claim(store: Any) -> None:
    _seed(store)
    store.apply_command(_command("cmd-doc", "document.review", DOC_ID, {"outcome": "confirmed"}, base_version=None))
    reopened = store.apply_command(_command("cmd-reopen", "document.reopen", DOC_ID, {}, base_version=None))
    assert reopened.outcome == "applied"
    open_claim = store.claims.open_for("document", DOC_ID)
    assert open_claim is not None


def test_rejected_command_records_received_and_rejected_atomically(store: Any) -> None:
    _seed(store)
    outcome = store.apply_command(_command("cmd-bad", "unknown.kind", PAGE_ID, {}, base_version=None))
    assert outcome.outcome == "rejected"
    command = store.commands.get("cmd-bad")
    assert command is not None and command.outcome == "rejected"
    assert store.pages.require(PAGE_ID).revision == 1


def test_the_cursor_is_monotonic_and_stored_in_sync_state(store: Any) -> None:
    assert store.applied_through() == 0
    assert store.advance_applied_through(7) == 7
    assert store.advance_applied_through(3) == 7
    assert store.applied_through() == 7


def test_rebuild_reproduces_command_outcomes_after_apply(store: Any) -> None:
    _seed(store)
    store.apply_command(_command("cmd-1", "page.ticks", PAGE_ID, {"ticks": [{"ordinal": 1, "checked": True}]}))
    store.apply_command(_command("cmd-2", "page.ticks", PAGE_ID, {"ticks": [{"ordinal": 1, "checked": False}]}))
    assert store.commands.get("cmd-2").outcome == "parked"
    store.rebuild_all()
    assert store.commands.get("cmd-1").outcome == "applied"
    assert store.commands.get("cmd-2").outcome == "parked"
    assert store.verify_chain() == ()


def test_identify_command_proposes_records_and_merges_refs(store: Any) -> None:
    _seed(store)
    payload = {
        "item_id": "doc-item",
        "people": [
            {"id": "p-aria", "name": "Aria Barlow"},
            {
                "id": "p-new",
                "name": "New Person",
                "status": "proposed",
                "relation": "Mentioned in A letter",
                "basis": {"text": "New Person drove us", "by": "the document", "when": "1960"},
            },
        ],
        "places": [
            {
                "id": "pl-new",
                "name": "New Place",
                "status": "proposed",
                "note": "Mentioned in A letter — location unknown.",
                "basis": {"text": "New Place", "by": "the document", "when": "1960"},
            }
        ],
    }
    outcome = store.apply_command(_command("cmd-identify", "item.identify", "doc-item", payload, base_version=None))
    assert outcome.outcome == "applied"
    item = store.items.require("doc-item")
    assert item.identified is True
    assert [(ref.id, ref.status) for ref in item.people_refs] == [("p-aria", "proposed"), ("p-new", "proposed")]
    assert [(ref.id, ref.status) for ref in item.place_refs] == [("pl-new", "proposed")]
    aria = store.people.require("p-aria")
    assert aria.status == "confirmed" and aria.version == 1
    person = store.people.require("p-new")
    assert person.status == "proposed"
    assert person.basis == {"text": "New Person drove us", "by": "the document", "when": "1960"}
    place = store.places.require("pl-new")
    assert place.status == "proposed"
    version = item.version
    replay = store.apply_command(_command("cmd-identify", "item.identify", "doc-item", payload, base_version=None))
    assert replay.outcome == "applied"
    assert store.items.require("doc-item").version == version
    store.rebuild_all()
    assert store.items.require("doc-item").identified is True
    assert store.people.require("p-new").status == "proposed"


def test_identify_command_parks_when_a_matched_record_is_missing(store: Any) -> None:
    _seed(store)
    payload = {"item_id": "doc-item", "people": [{"id": "p-ghost", "name": "Ghost"}], "places": []}
    request = _command("cmd-identify-missing", "item.identify", "doc-item", payload, base_version=None)
    outcome = store.apply_command(request)
    assert outcome.outcome == "parked"
    assert "p-ghost" in outcome.reason
    assert store.items.require("doc-item").identified is False
    assert store.people.get("p-ghost") is None


def test_identify_command_parks_on_a_rejected_person_instead_of_silently_skipping(store: Any) -> None:
    _seed(store)
    with store.change(actor="review") as change:
        change.people.save(Person.from_dict({"id": "p-rejected", "name": "Rejected", "status": "rejected"}))
    payload = {
        "item_id": "doc-item",
        "people": [
            {
                "id": "p-rejected",
                "name": "Rejected",
                "status": "proposed",
                "relation": "Mentioned in A letter",
                "basis": {"text": "Rejected", "by": "the document", "when": "1960"},
            }
        ],
        "places": [],
    }
    request = _command("cmd-identify-rejected", "item.identify", "doc-item", payload, base_version=None)
    outcome = store.apply_command(request)
    assert outcome.outcome == "parked"
    assert "rejected" in outcome.reason
    assert store.items.require("doc-item").identified is False
    assert store.people.require("p-rejected").status == "rejected"
