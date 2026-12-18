"""B6d — the grouping writes documents, page links and the tombstone.

The grouping's plan is one `Change`: a document the plan still has is created or
superseded, one it dropped is tombstoned (a `deleted` event, the row kept and
every read filtering it), and the exporter rewrites `boundaries.json` and the
record's boundaries from the live documents. A re-run that matches the database
writes nothing. The suite runs on both stores (TECHSPEC/08 §19.7).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.archive.archive import Archive
from loft.archive.compat_documents import BoundariesCompatibility
from loft.live.adopt_writes import AdoptWrites
from loft.live.document_writes import DocumentDecision, DocumentWrites
from loft.live.file_store import MemoryStore
from loft.live.store import LiveStore
from loft.pipeline.stage_writes import StageWrites
from loft.pipeline.sync import record_confirmation
from loft.records.batch_record import BatchRecord
from loft.records.boundary import Boundary
from loft.records.confirmation import Confirmation
from loft.records.records import Item

BATCH = "adopt-0001"
PAGES = {"p1.jpg": "hash-1", "p2.jpg": "hash-2", "p3.jpg": "hash-3"}


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _registry(tmp_path: Path) -> Path:
    registry = tmp_path / "registry"
    registry.mkdir()
    record = BatchRecord(
        batch_id=BATCH,
        path=tmp_path / "pile",
        arrived_at="2026-12-03T10:00:00+00:00",
        pages=dict(PAGES),
        fingerprint=sorted(PAGES.values()),
    )
    _ = (registry / f"{BATCH}.json").write_text(json.dumps(record.to_dict()), encoding="utf-8")
    return registry


def _stages(store: Any, tmp_path: Path) -> StageWrites:
    return StageWrites(store, tmp_path / "work", _registry(tmp_path))


def _boundaries() -> list[Boundary]:
    return [Boundary(pages=["p1.jpg", "p2.jpg"], greeting="Dear Mum"), Boundary(pages=["p3.jpg"])]


def test_group_writes_the_documents_the_pages_and_the_boundaries(store: Any, tmp_path: Path) -> None:
    _ = AdoptWrites(store).register(BatchRecord(batch_id=BATCH, path=tmp_path / "pile", pages=dict(PAGES)))
    stages = _stages(store, tmp_path)

    stages.group(BATCH, _boundaries())

    documents = store.documents.for_batch(BATCH)
    assert [document.doc_index for document in documents] == [1, 2]
    assert [document.greeting for document in documents] == ["Dear Mum", None]
    assert [page.page_id for page in store.documents.pages(documents[0].document_id)] == [
        f"{BATCH}/p1.jpg",
        f"{BATCH}/p2.jpg",
    ]
    path = tmp_path / "work" / BATCH / "ocr-guess" / "boundaries.json"
    assert path.read_text(encoding="utf-8") == (
        '[\n {\n  "pages": [\n   "p1.jpg",\n   "p2.jpg"\n  ],\n  "greeting": "Dear Mum",\n'
        '  "signoff": null\n },\n {\n  "pages": [\n   "p3.jpg"\n  ],\n  "greeting": null,\n'
        '  "signoff": null\n }\n]\n'
    )
    registry = json.loads((tmp_path / "registry" / f"{BATCH}.json").read_text(encoding="utf-8"))
    assert registry["boundaries"][1]["pages"] == ["p3.jpg"]


def test_a_second_group_is_a_no_op(store: Any, tmp_path: Path) -> None:
    _ = AdoptWrites(store).register(BatchRecord(batch_id=BATCH, path=tmp_path / "pile", pages=dict(PAGES)))
    stages = _stages(store, tmp_path)
    stages.group(BATCH, _boundaries())
    [first, second] = store.documents.for_batch(BATCH)
    before = [len(store.events_for(document.document_id, entity_kind="document")) for document in (first, second)]

    stages.group(BATCH, _boundaries())

    assert [
        len(store.events_for(document.document_id, entity_kind="document"))
        for document in store.documents.for_batch(BATCH)
    ] == before


def _item() -> Item:
    return Item(
        {
            "id": "doc-2026-01-01",
            "type": "document",
            "assets": [],
            "people": [],
            "places": [],
            "themes": [],
            "orgs": [],
            "items": [],
            "title": "A letter",
            "date": "2026-01-01",
            "date_precision": "exact",
            "status": "catalogued",
        }
    )


def test_confirm_writes_the_reviewed_document(store: Any, tmp_path: Path) -> None:
    _ = AdoptWrites(store).register(BatchRecord(batch_id=BATCH, path=tmp_path / "pile", pages=dict(PAGES)))
    _stages(store, tmp_path).group(BATCH, _boundaries())

    document = DocumentWrites(store).confirm(
        BATCH,
        DocumentDecision(
            pages=("p1.jpg", "p2.jpg"),
            status="confirmed",
            item=_item(),
            text="the words",
            confirmed_at="2026-12-03T12:00:00+00:00",
        ),
    )

    assert (document.status, document.item_id) == ("confirmed", "doc-2026-01-01")
    assert (document.title, document.date, document.date_precision) == ("A letter", "2026-01-01", "exact")
    assert document.text_sha is not None
    assert document.confirmed_at == "2026-12-03T12:00:00+00:00"


def test_a_rejection_clears_the_document(store: Any, tmp_path: Path) -> None:
    _ = AdoptWrites(store).register(BatchRecord(batch_id=BATCH, path=tmp_path / "pile", pages=dict(PAGES)))
    _stages(store, tmp_path).group(BATCH, _boundaries())

    document = DocumentWrites(store).confirm(
        BATCH,
        DocumentDecision(pages=("p1.jpg", "p2.jpg"), status="rejected", item=None, text=None, confirmed_at=None),
    )

    assert (document.status, document.item_id, document.text_sha) == ("rejected", None, None)


def test_a_confirmation_for_an_unknown_page_set_fails_loudly(store: Any, tmp_path: Path) -> None:
    _ = AdoptWrites(store).register(BatchRecord(batch_id=BATCH, path=tmp_path / "pile", pages=dict(PAGES)))
    _stages(store, tmp_path).group(BATCH, _boundaries())

    with pytest.raises(Exception, match="no document for pages"):
        DocumentWrites(store).confirm(
            BATCH,
            DocumentDecision(
                pages=("p1.jpg",),
                status="confirmed",
                item=_item(),
                text="words",
                confirmed_at="2026-12-03T12:00:00+00:00",
            ),
        )


def test_record_confirmation_writes_the_document_and_the_registry(store: Any, tmp_path: Path) -> None:
    _ = AdoptWrites(store).register(BatchRecord(batch_id=BATCH, path=tmp_path / "pile", pages=dict(PAGES)))
    _stages(store, tmp_path).group(BATCH, _boundaries())
    archive = Archive(MemoryStore())
    export = BoundariesCompatibility(store, tmp_path / "work", tmp_path / "registry")
    archive.bind_document_service(DocumentWrites(store), export.write_record)
    boundary = Boundary(
        pages=["p1.jpg", "p2.jpg"],
        confirmation=Confirmation(
            batch_id=BATCH,
            doc_index=1,
            text="the words",
            confirmed_at="2026-12-03T12:00:00+00:00",
        ),
    )

    item_id = record_confirmation(
        BATCH,
        1,
        boundary,
        "the words",
        archive=archive,
        title="A letter",
        date="2026-01-01",
        date_precision="exact",
        registry_dir=tmp_path / "registry",
    )

    document = store.documents.require(f"{BATCH}/doc-1")
    assert (document.status, document.item_id) == ("confirmed", item_id)
    assert document.confirmed_at == "2026-12-03T12:00:00+00:00"
    record = json.loads((tmp_path / "registry" / f"{BATCH}.json").read_text(encoding="utf-8"))
    confirmed = next(entry for entry in record["boundaries"] if entry["pages"] == ["p1.jpg", "p2.jpg"])
    assert (confirmed["status"], confirmed["item_id"]) == ("confirmed", item_id)
    # the old confirmation path never rewrote boundaries.json: the hub merges the record
    written = json.loads((tmp_path / "work" / BATCH / "ocr-guess" / "boundaries.json").read_text(encoding="utf-8"))
    assert "status" not in written[0]


def test_a_regroup_recreates_a_tombstoned_document(store: Any, tmp_path: Path) -> None:
    """A tombstone is not an id's death: a grouping that brings the document
    back supersedes the tombstoned row, so its version keeps counting (the
    content-changed pile's restart is the first caller that needs this)."""
    _ = AdoptWrites(store).register(BatchRecord(batch_id=BATCH, path=tmp_path / "pile", pages=dict(PAGES)))
    stages = _stages(store, tmp_path)
    stages.group(BATCH, _boundaries())
    stages.group(BATCH, [Boundary(pages=["p1.jpg", "p2.jpg"], greeting="Dear Mum")])  # doc-2 dropped, doc-1 unchanged

    stages.group(BATCH, _boundaries())  # the pile's next grouping brings it back

    documents = store.documents.for_batch(BATCH)
    assert [document.document_id for document in documents] == [f"{BATCH}/doc-1", f"{BATCH}/doc-2"]
    assert [document.version for document in documents] == [1, 3]  # created, tombstoned, re-created
    assert [page.page_id for page in store.documents.pages(f"{BATCH}/doc-2")] == [f"{BATCH}/p3.jpg"]
    written = json.loads((tmp_path / "work" / BATCH / "ocr-guess" / "boundaries.json").read_text(encoding="utf-8"))
    assert [entry["pages"] for entry in written] == [["p1.jpg", "p2.jpg"], ["p3.jpg"]]


def test_a_shorter_group_tombstones_the_dropped_document(store: Any, tmp_path: Path) -> None:
    _ = AdoptWrites(store).register(BatchRecord(batch_id=BATCH, path=tmp_path / "pile", pages=dict(PAGES)))
    stages = _stages(store, tmp_path)
    stages.group(BATCH, _boundaries())
    dropped = f"{BATCH}/doc-2"

    stages.group(BATCH, [Boundary(pages=["p1.jpg", "p2.jpg", "p3.jpg"])])

    assert [document.document_id for document in store.documents.for_batch(BATCH)] == [f"{BATCH}/doc-1"]
    assert store.documents.get(dropped) is None
    assert store.documents.pages(dropped) == ()
    assert store.events_for(dropped, entity_kind="document")[-1]["event_type"] == "deleted"
    written = json.loads((tmp_path / "work" / BATCH / "ocr-guess" / "boundaries.json").read_text(encoding="utf-8"))
    assert len(written) == 1
