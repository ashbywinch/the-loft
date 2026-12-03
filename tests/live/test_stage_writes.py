"""B6a-ii — classify and orient write through the service.

The ported stage scenarios: a classify run is one change (one event per page)
and the exporter writes `classify.json` in the old writer's shape; a re-run
writes nothing; orient records the rotation and leaves the turned image to the
caller; a page the classifier has not named is absent from the file. The suite
runs on both stores (TECHSPEC/08 §19.7).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.live.adopt_writes import AdoptWrites
from loft.live.stage_writes import StageWrites, import_classes
from loft.live.store import LiveStore
from pipeline.batch_record import BatchRecord

BATCH = "adopt-0001"
PAGES = {"p1.jpg": "hash-1", "p2.jpg": "hash-2"}


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _record() -> BatchRecord:
    return BatchRecord(
        batch_id=BATCH,
        path=Path("/scans/pile"),
        arrived_at="2026-12-03T10:00:00+00:00",
        pages=dict(PAGES),
        fingerprint=sorted(PAGES.values()),
    )


def _batch(store: Any) -> BatchRecord:
    record = _record()
    _ = AdoptWrites(store).register(record)
    return record


def _page_id(page: str) -> str:
    return f"{BATCH}/{page}"


def test_classify_writes_the_categories_and_exports_the_file(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work")

    written = stages.classify(BATCH, {"p1.jpg": "handwriting", "p2.jpg": "photograph"})

    assert written == {"p1.jpg": {"kind": "handwriting"}, "p2.jpg": {"kind": "photograph"}}
    assert store.pages.require(_page_id("p1.jpg")).category == "handwriting"
    assert store.pages.require(_page_id("p2.jpg")).category == "photograph"
    path = tmp_path / "work" / BATCH / "classify.json"
    assert path.read_text(encoding="utf-8") == (
        '{\n "p1.jpg": {\n  "kind": "handwriting"\n },\n "p2.jpg": {\n  "kind": "photograph"\n }\n}\n'
    )
    assert len(store.events_for(_page_id("p1.jpg"), entity_kind="page")) == 2  # adopted, then classified


def test_a_second_classify_writes_nothing(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work")
    categories = {"p1.jpg": "handwriting", "p2.jpg": "photograph"}
    _ = stages.classify(BATCH, categories)
    before = len(store.events_for(_page_id("p1.jpg"), entity_kind="page"))

    assert stages.classify(BATCH, categories) == {"p1.jpg": {"kind": "handwriting"}, "p2.jpg": {"kind": "photograph"}}
    assert len(store.events_for(_page_id("p1.jpg"), entity_kind="page")) == before


def test_classify_leaves_an_unnamed_page_out_of_the_file(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work")

    assert stages.classify(BATCH, {"p1.jpg": "printed"}) == {"p1.jpg": {"kind": "printed"}}
    assert store.pages.require(_page_id("p2.jpg")).category == ""


def test_orient_records_the_rotations(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work")

    stages.orient(BATCH, {"p1.jpg": 90, "p2.jpg": 0})

    assert store.pages.require(_page_id("p1.jpg")).rotation == 90
    assert store.pages.require(_page_id("p2.jpg")).rotation == 0
    assert len(store.events_for(_page_id("p1.jpg"), entity_kind="page")) == 2  # adopted, then turned
    assert len(store.events_for(_page_id("p2.jpg"), entity_kind="page")) == 1  # upright already: no write


def test_a_second_orient_writes_nothing(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work")
    stages.orient(BATCH, {"p1.jpg": 90})
    before = len(store.events_for(_page_id("p1.jpg"), entity_kind="page"))

    stages.orient(BATCH, {"p1.jpg": 90})

    assert len(store.events_for(_page_id("p1.jpg"), entity_kind="page")) == before


def _registry(record: BatchRecord, tmp_path: Path) -> Path:
    registry = tmp_path / "registry"
    registry.mkdir(exist_ok=True)
    _ = (registry / f"{record.batch_id}.json").write_text(json.dumps(record.to_dict()), encoding="utf-8")
    return registry


def test_the_opening_import_fills_the_pages_with_no_category(store: Any, tmp_path: Path) -> None:
    record = _batch(store)
    work = tmp_path / "work"
    path = work / BATCH / "classify.json"
    path.parent.mkdir(parents=True)
    _ = path.write_text(
        json.dumps({"p1.jpg": {"kind": "handwriting"}, "p2.jpg": {"kind": "printed"}}), encoding="utf-8"
    )

    assert import_classes(store, work, _registry(record, tmp_path)) == (BATCH,)
    assert store.pages.require(_page_id("p1.jpg")).category == "handwriting"
    assert store.pages.require(_page_id("p2.jpg")).category == "printed"
    assert import_classes(store, work, _registry(record, tmp_path)) == ()


def test_the_opening_import_never_regresses_a_newer_category(store: Any, tmp_path: Path) -> None:
    record = _batch(store)
    work = tmp_path / "work"
    path = work / BATCH / "classify.json"
    path.parent.mkdir(parents=True)
    _ = path.write_text(json.dumps({"p1.jpg": {"kind": "handwriting"}}), encoding="utf-8")
    assert import_classes(store, work, _registry(record, tmp_path)) == (BATCH,)

    # a stale export says something else; the database's category is newer
    _ = path.write_text(json.dumps({"p1.jpg": {"kind": "printed"}}), encoding="utf-8")

    assert import_classes(store, work, _registry(record, tmp_path)) == ()
    assert store.pages.require(_page_id("p1.jpg")).category == "handwriting"
