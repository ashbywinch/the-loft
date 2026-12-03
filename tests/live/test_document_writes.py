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

from loft.live.adopt_writes import AdoptWrites
from loft.live.stage_writes import StageWrites
from loft.live.store import LiveStore
from pipeline.batch_record import BatchRecord
from pipeline.boundary import Boundary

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
