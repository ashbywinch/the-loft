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
