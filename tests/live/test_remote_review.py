"""D6 — the remote review: open claims only, confirmation and reopen round-trip.

The release's review half is the open claims; applying a remote document
confirmation resolves the claim and drops the document from review, and a
reopen opens a new claim whose payload the next release carries. The suite
runs on both stores (TECHSPEC/08 §19.7)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from loft.archive.export.snapshot import Snapshot
from loft.live.batch_row import BatchState, ScanState
from loft.live.claim_row import ClaimOpening
from loft.live.document_row import DocumentState
from loft.live.outbox import CommandRequest
from loft.live.page_row import PageState
from loft.live.store import LiveStore
from loft.records.records import Item
from loft.records.rows_reading import RowsReading

BATCH = "b1"
PAGE_ID = f"{BATCH}/p1.jpg"
OPEN_DOC = f"{BATCH}/doc-1"
CONFIRMED_DOC = f"{BATCH}/doc-2"
NOW = datetime(2026, 12, 16, 12, 0, 0, tzinfo=UTC)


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
            "words": [],
        }
    )


def _item(item_id: str) -> Item:
    return Item.from_dict(
        {
            "id": item_id,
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
    )


def _seed(store: Any) -> str:
    with store.change(actor="import") as change:
        change.items.save(_item("doc-item"), content=(), files={})
        change.items.save(_item("doc-item-2"), content=(), files={})
        batch = BatchState(
            batch_id=BATCH,
            label="A pile",
            source="external",
            path="/scans/pile",
            status="review",
            arrived_at="2026-12-15T10:00:00+00:00",
            started_at="",
            started_pid=0,
            started_host="",
            fingerprint=["page-sha"],
            content_changed=False,
        )
        change.batches.save(batch, (ScanState.of(batch, "p1.jpg", "page-sha", 0),))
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
                document_id=OPEN_DOC,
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
        change.documents.save(
            DocumentState(
                document_id=CONFIRMED_DOC,
                item_id="doc-item-2",
                batch_id=BATCH,
                doc_index=2,
                title="An agreed letter",
                date_json=None,
                date=None,
                date2=None,
                date_precision=None,
                status="confirmed",
                greeting=None,
                signoff=None,
                text_sha=None,
                confirmed_at="2026-12-15T11:00:00+00:00",
            ),
            (),
        )
        claim = change.claims.open_claim(
            ClaimOpening("document", OPEN_DOC, "document", OPEN_DOC, "disposition", f"{OPEN_DOC}: {PAGE_ID}")
        )
    return claim.claim_id


def _files(store: Any) -> dict[str, bytes]:
    return {file.path: file.body for file in Snapshot.capture(store, now=NOW).files}


def _command(command_id: str, kind: str, target_id: str, payload: dict[str, Any]) -> CommandRequest:
    return CommandRequest(
        command_id=command_id,
        actor="p-aria",
        kind=kind,
        target_id=target_id,
        payload=payload,
        base_version=None,
    )


def test_the_review_release_carries_the_local_hub_review_sections(store: Any) -> None:
    """The remote review hub must receive the same review work the local
    hub does: pending row checks, documents past the check, and batches still
    before it. The wire fields are the local batches answer's fields."""
    rows_doc = "rows/doc-1"
    ready_doc = "ready/doc-1"
    gate_doc = "gate/doc-1"
    direct_reading = RowsReading.from_dict(
        {
            "page": "p1.jpg",
            "width": 600,
            "height": 1600,
            "rotation": 0,
            "revision": 1,
            "lines": [
                {
                    "index": 0,
                    "text": "printed line",
                    "box": [],
                    "orientation": 0,
                    "box_source": "direct",
                    "words": [],
                }
            ],
        }
    )

    def batch(batch_id: str, label: str, sha: str) -> BatchState:
        return BatchState(
            batch_id=batch_id,
            label=label,
            source="external",
            path=f"/scans/{batch_id}",
            status="review",
            arrived_at="2026-12-15T10:00:00+00:00",
            started_at="",
            started_pid=0,
            started_host="",
            fingerprint=[sha],
            content_changed=False,
        )

    def document(document_id: str, batch_id: str, title: str) -> DocumentState:
        return DocumentState(
            document_id=document_id,
            item_id=None,
            batch_id=batch_id,
            doc_index=1,
            title=title,
            date_json=None,
            date=None,
            date2=None,
            date_precision=None,
            status="review",
            greeting=None,
            signoff=None,
            text_sha=None,
            confirmed_at=None,
        )

    def page(page_id: str, category: str, status: str) -> PageState:
        return PageState(
            page_id=page_id,
            image_asset_id=page_id,
            sha256=f"sha-{page_id}",
            revision=1,
            rotation=0,
            category=category,
            status=status,
        )

    with store.change(actor="import") as change:
        rows_batch = batch("rows", "Rows pile", "rows-sha")
        change.batches.save(rows_batch, (ScanState.of(rows_batch, "p1.jpg", "rows-sha", 0),))
        change.pages.save(page("rows/p1.jpg", "handwriting", "rows_pending"), reading=_reading())
        change.documents.save(document(rows_doc, "rows", "Rows document"), ("rows/p1.jpg",))
        change.batches.save(
            batch("ready", "Ready pile", "ready-sha"),
            (ScanState.of(batch("ready", "Ready pile", "ready-sha"), "p1.jpg", "ready-sha", 0),),
        )
        change.pages.save(page("ready/p1.jpg", "printed", "new"), reading=direct_reading)
        change.documents.save(document(ready_doc, "ready", "Ready document"), ("ready/p1.jpg",))
        change.batches.save(
            batch("gate", "Gate pile", "gate-sha"),
            (ScanState.of(batch("gate", "Gate pile", "gate-sha"), "p1.jpg", "gate-sha", 0),),
        )
        change.pages.save(page("gate/p1.jpg", "photograph", "classified"))
        change.documents.save(document(gate_doc, "gate", "Gate document"), ("gate/p1.jpg",))
    with store.change(actor="import") as change:
        _ = change.claims.open_claim(
            ClaimOpening("document", ready_doc, "document", ready_doc, "disposition", f"{ready_doc}: ready/p1.jpg")
        )

    files = _files(store)
    review_index = json.loads(files["review/index.json"])
    batches = {entry["batch_id"]: entry for entry in review_index["batches"]}

    assert set(batches) == {"rows", "ready", "gate"}
    assert batches["rows"]["pages_pending"] == ["p1.jpg"]
    assert batches["rows"]["documents_ready"] == []
    assert batches["rows"]["documents_partial"] == []
    assert batches["rows"]["boundaries"] == [{"pages": ["p1.jpg"], "greeting": None, "signoff": None}]
    assert batches["ready"]["pages_pending"] == []
    assert batches["ready"]["documents_ready"] == [0]
    assert batches["ready"]["documents_partial"] == []
    assert batches["ready"]["documents"] == [ready_doc]
    assert batches["gate"]["pages_pending"] == []
    assert batches["gate"]["documents_ready"] == []
    assert batches["gate"]["documents_partial"] == []
    assert [entry["document_id"] for entry in review_index["documents"]] == [ready_doc]

    ready_payload = json.loads(files[f"review/{ready_doc}.json"])
    assert ready_payload["pages"][0]["page"]["status"] == "transcripts_proposed"


def test_the_release_carries_only_open_claims_and_the_confirmation_and_reopen_round_trip(store: Any) -> None:
    claim_id = _seed(store)

    before = _files(store)
    review_index = json.loads(before["review/index.json"])
    assert [claim["claim_id"] for claim in review_index["claims"]] == [claim_id]
    assert [document["document_id"] for document in review_index["documents"]] == [OPEN_DOC]
    assert f"review/{OPEN_DOC}.json" in before
    assert f"review/{CONFIRMED_DOC}.json" not in before

    confirmed = store.apply_command(_command("cmd-confirm", "document.review", OPEN_DOC, {"outcome": "confirmed"}))
    assert confirmed.outcome == "applied"
    assert store.documents.require(OPEN_DOC).status == "confirmed"
    assert store.claims.open_for("document", OPEN_DOC) is None

    after_confirm = _files(store)
    confirmed_index = json.loads(after_confirm["review/index.json"])
    assert confirmed_index["claims"] == []
    assert confirmed_index["documents"] == []
    assert f"review/{OPEN_DOC}.json" not in after_confirm
    assert f"review/{CONFIRMED_DOC}.json" not in after_confirm

    reopened = store.apply_command(_command("cmd-reopen", "document.reopen", OPEN_DOC, {}))
    assert reopened.outcome == "applied"
    assert store.documents.require(OPEN_DOC).status == "review"
    reopened_claim = store.claims.open_for("document", OPEN_DOC)
    assert reopened_claim is not None and reopened_claim.claim_id != claim_id

    after_reopen = _files(store)
    reopened_index = json.loads(after_reopen["review/index.json"])
    assert [claim["claim_id"] for claim in reopened_index["claims"]] == [reopened_claim.claim_id]
    assert [document["document_id"] for document in reopened_index["documents"]] == [OPEN_DOC]
    payload = json.loads(after_reopen[f"review/{OPEN_DOC}.json"])
    assert payload["document"]["status"] == "review"
    assert [claim["claim_id"] for claim in payload["claims"]] == [reopened_claim.claim_id]
    assert payload["pages"][0]["rows"][0]["text"] == "one two"
