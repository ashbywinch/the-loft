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
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from loft.document.word import Word
from loft.live.adopt_writes import AdoptWrites
from loft.live.page_writes import PageWrites
from loft.live.store import LiveStore
from loft.pipeline.stage_writes import StageWrites, import_classes
from loft.records.batch_record import BatchRecord
from loft.records.boundary import Boundary
from loft.records.rows_reading import RowsReading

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
    stages = StageWrites(store, tmp_path / "work", tmp_path / "registry")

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
    stages = StageWrites(store, tmp_path / "work", tmp_path / "registry")
    categories = {"p1.jpg": "handwriting", "p2.jpg": "photograph"}
    _ = stages.classify(BATCH, categories)
    before = len(store.events_for(_page_id("p1.jpg"), entity_kind="page"))

    assert stages.classify(BATCH, categories) == {"p1.jpg": {"kind": "handwriting"}, "p2.jpg": {"kind": "photograph"}}
    assert len(store.events_for(_page_id("p1.jpg"), entity_kind="page")) == before


def test_classify_leaves_an_unnamed_page_out_of_the_file(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work", tmp_path / "registry")

    assert stages.classify(BATCH, {"p1.jpg": "printed"}) == {"p1.jpg": {"kind": "printed"}}
    assert store.pages.require(_page_id("p2.jpg")).category == ""


def test_orient_records_the_rotations(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work", tmp_path / "registry")

    stages.orient(BATCH, {"p1.jpg": 90, "p2.jpg": 0})

    assert store.pages.require(_page_id("p1.jpg")).rotation == 90
    assert store.pages.require(_page_id("p2.jpg")).rotation == 0
    assert len(store.events_for(_page_id("p1.jpg"), entity_kind="page")) == 2  # adopted, then turned
    assert len(store.events_for(_page_id("p2.jpg"), entity_kind="page")) == 1  # upright already: no write


def test_a_second_orient_writes_nothing(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work", tmp_path / "registry")
    stages.orient(BATCH, {"p1.jpg": 90})
    before = len(store.events_for(_page_id("p1.jpg"), entity_kind="page"))

    stages.orient(BATCH, {"p1.jpg": 90})

    assert len(store.events_for(_page_id("p1.jpg"), entity_kind="page")) == before


def _registry(record: BatchRecord, tmp_path: Path) -> Path:
    registry = tmp_path / "registry"
    registry.mkdir(exist_ok=True)
    _ = (registry / f"{record.batch_id}.json").write_text(json.dumps(record.to_dict()), encoding="utf-8")
    return registry


def test_a_read_writes_the_reading_its_rows_its_words_and_its_text(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work", tmp_path / "registry")
    reading = RowsReading(
        page="p1.jpg",
        width=100,
        height=200,
        lines=[
            {"index": 0, "text": "Hello", "box": [1, 2, 3, 4], "orientation": 0, "box_source": "reader", "words": []},
            {"index": 1, "text": "World", "box": [5, 6, 7, 8], "orientation": 0, "box_source": "reader", "words": []},
        ],
        words=(Word(1.0, 1.0, 9.0, 9.0, line=0, baseline=9.0, waistline=1.0),),
    )

    stages.read(BATCH, "p1.jpg", reading)

    page = store.pages.require(_page_id("p1.jpg"))
    assert page.revision == 2  # adopted, then read
    blob = store.pages.reading_blob(_page_id("p1.jpg"))
    assert blob is not None
    assert [line["text"] for line in blob.lines] == ["Hello", "World"]
    assert len(store.pages.rows(_page_id("p1.jpg"))) == 2
    guess = tmp_path / "work" / BATCH / "ocr-guess"
    assert json.loads((guess / "p1.rows.json").read_text(encoding="utf-8"))["lines"][1]["text"] == "World"
    assert json.loads((guess / "p1.words.json").read_text(encoding="utf-8"))["words"][0]["line"] == 0
    assert (guess / "p1.txt").read_text(encoding="utf-8") == "Hello\nWorld\n"


def test_a_re_read_supersedes_the_page_and_rewrites_the_files(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work", tmp_path / "registry")
    first = RowsReading(
        page="p1.jpg",
        width=100,
        height=200,
        lines=[{"index": 0, "text": "draft", "box": [1, 2, 3, 4], "orientation": 0, "box_source": "reader"}],
    )
    stages.read(BATCH, "p1.jpg", first)
    second = RowsReading(
        page="p1.jpg",
        width=100,
        height=200,
        lines=[{"index": 0, "text": "corrected", "box": [1, 2, 3, 4], "orientation": 0, "box_source": "rows-adjusted"}],
    )

    stages.read(BATCH, "p1.jpg", second)

    assert store.pages.require(_page_id("p1.jpg")).revision == 3
    guess = tmp_path / "work" / BATCH / "ocr-guess"
    assert json.loads((guess / "p1.rows.json").read_text(encoding="utf-8"))["lines"][0]["text"] == "corrected"
    assert (guess / "p1.txt").read_text(encoding="utf-8") == "corrected\n"
    # a reading with no words still leaves the empty file the old writer left
    assert json.loads((guess / "p1.words.json").read_text(encoding="utf-8")) == {"words": []}


def test_a_direct_read_writes_a_row_per_line_and_keeps_the_paragraphs(store: Any, tmp_path: Path) -> None:
    _batch(store)
    stages = StageWrites(store, tmp_path / "work", tmp_path / "registry")
    reading = RowsReading(
        page="p1.jpg",
        width=100,
        height=200,
        lines=[
            {
                "index": index,
                "text": text,
                "box": None,
                "orientation": 0,
                "box_source": "direct",
                "words": [],
                "kind": "body",
            }
            for index, text in enumerate(["Line one", "", "Line three"])
        ],
    )

    stages.direct(BATCH, "p1.jpg", reading, kind="printed")

    assert len(store.pages.rows(_page_id("p1.jpg"))) == 3
    guess = tmp_path / "work" / BATCH / "ocr-guess"
    assert (guess / "p1.txt").read_text(encoding="utf-8") == "Line one\n\nLine three\n"
    assert json.loads((guess / "p1.printed.json").read_text(encoding="utf-8")) == {
        "page": "p1.jpg",
        "chars": len("Line one\n\nLine three"),
    }


def test_the_surface_reads_the_batches_stage_state(store: Any, tmp_path: Path) -> None:
    """The surface the reconciler plans from: the categories, rotations,
    readings, page text and grouping the rows hold — and nothing for a page
    the batch does not have."""
    record = _batch(store)
    stages = StageWrites(store, tmp_path / "work", _registry(record, tmp_path))
    stages.classify(BATCH, {"p1.jpg": "handwriting"})
    stages.orient(BATCH, {"p1.jpg": 90})
    stages.read(
        BATCH,
        "p1.jpg",
        RowsReading(
            page="p1.jpg",
            width=100,
            height=200,
            lines=[
                {"index": 0, "text": "Hello", "box": [1, 2, 3, 4], "orientation": 0, "box_source": "reader"},
                {"index": 1, "text": "", "box": [5, 6, 7, 8], "orientation": 0, "box_source": "reader"},
                {"index": 2, "text": "World", "box": [9, 10, 11, 12], "orientation": 0, "box_source": "reader"},
            ],
        ),
    )
    stages.group(BATCH, [Boundary(pages=["p1.jpg"])])

    assert stages.categories(BATCH) == {"p1.jpg": "handwriting"}
    assert stages.rotations(BATCH) == {"p1.jpg": 90, "p2.jpg": 0}
    assert stages.reading(BATCH, "p1.jpg") is not None
    assert stages.page_text(BATCH, "p1.jpg") == "Hello\n\nWorld"
    assert stages.reading(BATCH, "p2.jpg") is None
    assert stages.page_text(BATCH, "p2.jpg") is None
    assert stages.grouped(BATCH)
    assert not stages.grouped("adopt-9999")


def test_the_surface_reads_the_reviewers_correction(store: Any, tmp_path: Path) -> None:
    """The drawn lines read back as the blob the reviewer wrote, with the sha a
    reading built from them must carry."""
    _batch(store)
    stages = StageWrites(store, tmp_path / "work", tmp_path / "registry")
    drawn = b'{"lines": [[[0.1, 0.1], [0.9, 0.1]]]}'

    PageWrites(store).correct_rows(_page_id("p1.jpg"), drawn, actor="test")

    correction = stages.correction(BATCH, "p1.jpg")
    assert correction is not None
    assert correction.sha256 == store.pages.adjustment(_page_id("p1.jpg")).sha256
    assert correction.blob == drawn
    assert stages.correction(BATCH, "p2.jpg") is None


def test_the_surface_tells_a_direct_read_from_a_row_read(store: Any, tmp_path: Path) -> None:
    """A page's read provenance is the reading's `box_source`, so the read
    chain knows a direct page without a work-file marker."""
    _batch(store)
    stages = StageWrites(store, tmp_path / "work", tmp_path / "registry")
    stages.read(
        BATCH,
        "p1.jpg",
        RowsReading(
            page="p1.jpg",
            width=100,
            height=200,
            lines=[{"index": 0, "text": "a row", "box": [1, 2, 3, 4], "orientation": 0, "box_source": "reader"}],
        ),
    )
    stages.direct(
        BATCH,
        "p2.jpg",
        RowsReading(
            page="p2.jpg",
            width=100,
            height=200,
            lines=[{"index": 0, "text": "printed", "box": [], "orientation": 0, "box_source": "direct"}],
        ),
        kind="printed",
    )

    assert not stages.has_direct_read(BATCH, "p1.jpg")
    assert stages.has_direct_read(BATCH, "p2.jpg")


def test_a_restart_clears_the_pages_stage_state_and_the_documents(store: Any, tmp_path: Path) -> None:
    """A content-changed pile restarts from the image: one change clears every
    page's category, rotation, reading and correction and tombstones the
    documents, and the same state replays from the event log."""
    record = _batch(store)
    stages = StageWrites(store, tmp_path / "work", _registry(record, tmp_path))
    stages.classify(BATCH, {"p1.jpg": "handwriting"})
    stages.orient(BATCH, {"p1.jpg": 90})
    stages.read(
        BATCH,
        "p1.jpg",
        RowsReading(
            page="p1.jpg",
            width=100,
            height=200,
            lines=[{"index": 0, "text": "a row", "box": [1, 2, 3, 4], "orientation": 0, "box_source": "reader"}],
        ),
    )
    stages.group(BATCH, [Boundary(pages=["p1.jpg"], greeting="Dear Mum")])
    before = len(store.events_for(_page_id("p1.jpg"), entity_kind="page"))

    stages.restart(BATCH)

    page = store.pages.require(_page_id("p1.jpg"))
    assert (page.category, page.rotation, page.status) == ("", 0, "new")
    assert store.pages.reading(_page_id("p1.jpg")) is None
    assert store.pages.rows(_page_id("p1.jpg")) == ()
    assert store.pages.adjustment(_page_id("p1.jpg")) is None
    assert store.documents.for_batch(BATCH) == ()
    assert store.events_for(f"{BATCH}/doc-1", entity_kind="document")[-1]["event_type"] == "deleted"
    assert not stages.grouped(BATCH)
    assert len(store.events_for(_page_id("p1.jpg"), entity_kind="page")) == before + 1
    assert not (tmp_path / "work" / BATCH / "classify.json").exists()
    assert not (tmp_path / "work" / BATCH / "ocr-guess").exists()

    stages.restart(BATCH)  # nothing left to clear: no second event
    assert len(store.events_for(_page_id("p1.jpg"), entity_kind="page")) == before + 1

    store.rebuild_pipeline()
    assert store.pages.require(_page_id("p1.jpg")).category == ""
    assert store.pages.reading(_page_id("p1.jpg")) is None
    assert store.pages.rows(_page_id("p1.jpg")) == ()
    assert store.documents.for_batch(BATCH) == ()


def test_a_restart_keeps_a_confirmed_document(store: Any, tmp_path: Path) -> None:
    """The reviewer's agreement is never the grouping's to erase: a restart
    tombstones the draft documents and leaves the confirmed one."""
    record = _batch(store)
    stages = StageWrites(store, tmp_path / "work", _registry(record, tmp_path))
    stages.group(BATCH, [Boundary(pages=["p1.jpg"], greeting="Dear Mum"), Boundary(pages=["p2.jpg"])])
    with store.change(actor="review") as change:
        current = change.documents.require(f"{BATCH}/doc-1")
        _ = change.documents.save(
            replace(current, status="confirmed", item_id="item-1"),
            (f"{BATCH}/p1.jpg",),
            base=current.version,
        )

    stages.restart(BATCH)

    assert [document.document_id for document in store.documents.for_batch(BATCH)] == [f"{BATCH}/doc-1"]
    assert store.documents.require(f"{BATCH}/doc-1").status == "confirmed"
    assert stages.grouped(BATCH)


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
