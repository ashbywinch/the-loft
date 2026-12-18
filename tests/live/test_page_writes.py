"""B4a — the page's row correction writes through the service.

The ported correction scenarios: the reviewer's drawn lines are one `Change`
(the `row_adjustments` blob), the page's rows derive from the reading plus
that blob (never rebuilt by the write), and the compatibility exporter writes
the two old work files the review surface and the worker read — byte-identical
to the old writer. The suite runs on both stores (TECHSPEC/08 §19.7).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.archive.archive import Archive
from loft.archive.compat_pages import PageCompatibility, PageExportError
from loft.document.row_adjustments import RowAdjustments
from loft.live.errors import NotFound
from loft.live.file_store import MemoryStore
from loft.live.page_row import PageState, RowCheck, RowLink, RowTick
from loft.live.page_writes import PageWrites
from loft.live.store import LiveStore
from loft.pipeline.sync import BatchReadings, apply_row_adjustments
from loft.records.rows_reading import RowsReading

BATCH = "adopt-0001"
PAGE = "p1.jpg"
PAGE_ID = f"{BATCH}/{PAGE}"
DRAWN = {"lines": [[[0.05, 0.278], [0.55, 0.278]]]}


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _reading() -> dict[str, Any]:
    """The page's reading as the read stage writes it (rows.json)."""
    return {
        "page": PAGE,
        "width": 600,
        "height": 1600,
        "rotation": 0,
        "revision": 1,
        "lines": [{"index": 0, "text": "one two", "box": [50, 400, 550, 500], "words": []}],
    }


def _words() -> dict[str, Any]:
    return {
        "words": [
            {"x0": 60, "y0": 420, "x1": 160, "y1": 470, "line": 0, "baseline": 470, "waistline": 420},
            {"x0": 200, "y0": 420, "x1": 300, "y1": 470, "line": 0, "baseline": 470, "waistline": 420},
        ]
    }


def _drawn() -> str:
    """The drawn lines exactly as the old writer persists them."""
    return json.dumps(RowAdjustments.from_dict(DRAWN).to_dict(), ensure_ascii=False, indent=1) + "\n"


def _seed_page(store: Any) -> None:
    """The page as the import writes it: the reading blob carries the words
    the correction groups (the exporter derives the rows from them)."""
    with store.change(actor="import") as change:
        change.pages.save(
            PageState(
                page_id=PAGE_ID,
                image_asset_id=PAGE_ID,
                sha256="hash-1",
                revision=1,
                rotation=0,
                category="writing",
                status="rows_pending",
            ),
            reading=RowsReading.from_dict({**_reading(), "words": _words()["words"]}),
        )


def _work_files(work_dir: Path) -> None:
    """The work tree the correction reads: the reading and its words."""
    guess = work_dir / BATCH / "ocr-guess"
    guess.mkdir(parents=True, exist_ok=True)
    (guess / "p1.rows.json").write_text(json.dumps(_reading()), encoding="utf-8")
    (guess / "p1.words.json").write_text(json.dumps(_words()), encoding="utf-8")


def _registry(registry_dir: Path) -> None:
    """The batch record a drawn line requeues (the worker's queue)."""
    registry_dir.mkdir(parents=True, exist_ok=True)
    (registry_dir / f"{BATCH}.json").write_text(
        json.dumps(
            {
                "batch_id": BATCH,
                "path": str(registry_dir.parent / "scans" / BATCH),
                "status": "review",
                "arrived_at": "2026-10-27T12:00:00+00:00",
                "pages": {PAGE: "hash-1"},
                "fingerprint": ["hash-1"],
            }
        ),
        encoding="utf-8",
    )


def test_ticks_are_one_change_per_reviewer_and_keep_the_other_reviewer(store: Any) -> None:
    """The surface's ticks replace only the signed-in reviewer's rows: one
    change each, the reading and rows untouched, the other reviewer's ticks
    kept."""
    _seed_page(store)
    reading_before = store.pages.reading(PAGE_ID)
    rows_before = store.pages.rows(PAGE_ID)
    writes = PageWrites(store)
    with store.change(actor="p-alex") as change:
        change.pages.set_checks(
            PAGE_ID,
            (RowCheck(page_id=PAGE_ID, ordinal=1, reviewer_person_id="p-alex", state="checked", at="2026-01-01"),),
        )
    writes.set_checks(PAGE_ID, (RowTick(ordinal=1, state="unchecked"),), reviewer_person_id="p-alex", actor="p-alex")
    writes.set_checks(PAGE_ID, (RowTick(ordinal=1, state="checked"),), reviewer_person_id="p-other", actor="p-other")

    assert {(check.reviewer_person_id, check.state) for check in store.pages.checks(PAGE_ID)} == {
        ("p-alex", "unchecked"),
        ("p-other", "checked"),
    }
    assert store.pages.reading(PAGE_ID) == reading_before
    assert store.pages.rows(PAGE_ID) == rows_before


def test_links_are_one_change_and_keep_the_page(store: Any) -> None:
    """A placement is one change; the reading and the ticks stay."""
    _seed_page(store)
    reading_before = store.pages.reading(PAGE_ID)
    writes = PageWrites(store)
    writes.set_links(
        PAGE_ID,
        (RowLink(page_id=PAGE_ID, insertion_row=2, target_row=1, char_offset=4, state="proposed"),),
        actor="p-alex",
    )

    assert [
        (link.insertion_row, link.target_row, link.char_offset, link.state) for link in store.pages.links(PAGE_ID)
    ] == [(2, 1, 4, "proposed")]
    assert store.pages.reading(PAGE_ID) == reading_before
    assert [event["event_type"] for event in store.events_for(PAGE_ID, entity_kind="page")] == [
        "created",
        "superseded",
    ]


def test_a_correction_is_one_change_and_keeps_the_reading(store: Any) -> None:
    """The reading and its rows are untouched: the correction is the drawn
    blob plus the page's revision, and the corrected rows derive from them."""
    _seed_page(store)
    reading_before = store.pages.reading(PAGE_ID)
    rows_before = store.pages.rows(PAGE_ID)
    page = PageWrites(store).correct_rows(PAGE_ID, _drawn().encode("utf-8"), actor="p-editor")
    assert page.revision == 2
    assert [event["event_type"] for event in store.events_for(PAGE_ID, entity_kind="page")] == ["created", "superseded"]
    adjustment = store.pages.adjustment(PAGE_ID)
    assert adjustment is not None
    assert store.content.get(adjustment.sha256).decode("utf-8") == _drawn()
    assert store.pages.reading(PAGE_ID) == reading_before  # the reading blob is never rewritten
    assert store.pages.rows(PAGE_ID) == rows_before  # nor its rows


def test_a_second_correction_supersedes_the_first_and_keeps_its_blob(store: Any) -> None:
    _seed_page(store)
    writes = PageWrites(store)
    writes.correct_rows(PAGE_ID, _drawn().encode("utf-8"), actor="p-editor")
    first = store.pages.adjustment(PAGE_ID)
    assert first is not None
    other = json.dumps({"lines": [[[0.1, 0.6], [0.9, 0.6]]]}) + "\n"
    page = writes.correct_rows(PAGE_ID, other.encode("utf-8"), actor="p-editor")
    assert page.revision == 3
    second = store.pages.adjustment(PAGE_ID)
    assert second is not None and second.sha256 != first.sha256
    assert store.content.get(first.sha256).decode("utf-8") == _drawn()  # the old correction stays


def test_correcting_an_unknown_page_raises(store: Any) -> None:
    with pytest.raises(NotFound):
        PageWrites(store).correct_rows(PAGE_ID, _drawn().encode("utf-8"), actor="p-editor")


def test_the_exporter_writes_the_same_files_as_the_old_writer(store: Any, tmp_path: Path) -> None:
    """The strong check: the old path and the flipped path each write the
    two work files from the same reading and drawn lines — byte-identical."""
    old_dir = tmp_path / "old"
    new_dir = tmp_path / "new"
    _work_files(old_dir)
    _work_files(new_dir)
    _registry(tmp_path / "registry")
    adjustments = RowAdjustments.from_dict(DRAWN)
    _ = apply_row_adjustments(BATCH, PAGE, adjustments, old_dir, registry_dir=tmp_path / "registry")

    _seed_page(store)
    archive = Archive(MemoryStore())
    export = PageCompatibility(store, new_dir)
    archive.bind_page_service(PageWrites(store), export.write)
    _ = apply_row_adjustments(BATCH, PAGE, adjustments, new_dir, registry_dir=tmp_path / "registry", archive=archive)

    old = BatchReadings(old_dir, BATCH)
    new = BatchReadings(new_dir, BATCH)
    assert new.adjustments_path(PAGE).read_bytes() == old.adjustments_path(PAGE).read_bytes()
    assert new.adjusted_rows_path(PAGE).read_bytes() == old.adjusted_rows_path(PAGE).read_bytes()


def test_the_exporter_refuses_a_reading_without_words(store: Any, tmp_path: Path) -> None:
    """A reading that carries no words cannot produce the corrected rows —
    writing them anyway would silently drop every word. Fail loud."""
    with store.change(actor="import") as change:
        change.pages.save(
            PageState(
                page_id=PAGE_ID,
                image_asset_id=PAGE_ID,
                sha256="hash-1",
                revision=1,
                rotation=0,
                category="writing",
                status="rows_pending",
            ),
            reading=RowsReading.from_dict(_reading()),
        )
    PageWrites(store).correct_rows(PAGE_ID, _drawn().encode("utf-8"), actor="p-editor")
    with pytest.raises(PageExportError, match="no words"):
        PageCompatibility(store, tmp_path).write(PAGE_ID)


def test_the_exporter_writes_nothing_for_an_uncorrected_page(store: Any, tmp_path: Path) -> None:
    _seed_page(store)
    assert PageCompatibility(store, tmp_path).write(PAGE_ID) == ()
    assert not (tmp_path / BATCH).exists()


# -- B4b-i: the reviewer's rotation ------------------------------------------


def _rotated_reading(rotation: int) -> RowsReading:
    """The reading the rotate route hands the service: the remapped lines with
    the rotated words carried in the blob."""
    return RowsReading.from_dict({**_reading(), "rotation": rotation, "words": _words()["words"]})


def test_a_rotation_is_one_change(store: Any) -> None:
    _seed_page(store)
    page = PageWrites(store).rotate(PAGE_ID, 90, _rotated_reading(90), actor="p-editor")
    assert page.rotation == 90
    assert page.revision == 2
    assert [event["event_type"] for event in store.events_for(PAGE_ID, entity_kind="page")] == ["created", "superseded"]
    stored = store.pages.require(PAGE_ID)
    assert stored.rotation == 90
    blob = store.pages.reading_blob(PAGE_ID)
    assert blob is not None
    assert blob.rotation == 90
    assert blob.words  # the rotated words travel in the blob, so the exporter can write them


def test_a_rotation_to_the_applied_angle_writes_no_change(store: Any) -> None:
    """The route's angle is absolute: a duplicate delivery must not turn the
    page again."""
    _seed_page(store)
    page = PageWrites(store).rotate(PAGE_ID, 0, _rotated_reading(0), actor="p-editor")
    assert page.revision == 1
    assert [event["event_type"] for event in store.events_for(PAGE_ID, entity_kind="page")] == ["created"]


def test_rotating_an_unknown_page_raises(store: Any) -> None:
    with pytest.raises(NotFound):
        PageWrites(store).rotate(PAGE_ID, 90, _rotated_reading(90), actor="p-editor")


def test_the_exporter_writes_the_rotated_reading_and_words(store: Any, tmp_path: Path) -> None:
    _seed_page(store)
    PageWrites(store).rotate(PAGE_ID, 90, _rotated_reading(90), actor="p-editor")
    assert PageCompatibility(store, tmp_path).write_rotation(PAGE_ID)
    readings = BatchReadings(tmp_path, BATCH)
    exported = json.loads(readings.rows_path(PAGE).read_text(encoding="utf-8"))
    assert exported["rotation"] == 90
    assert exported["revision"] == 2  # the page's revision — the layout's staleness signal
    assert "words" not in exported  # the work reading keeps its words in the words file
    words = json.loads(readings.words_path(PAGE).read_text(encoding="utf-8"))
    assert words["words"] == _words()["words"]
    assert not readings.adjustments_path(PAGE).exists()


def test_the_rotation_writes_the_same_reading_and_words_as_the_old_path(store: Any, tmp_path: Path) -> None:
    """The strong check: the old rotate and the flipped path, from the same
    reading and words, write the same files. The revision is the one intended
    difference — the file carries the page's revision (the staleness signal)
    where the old writer carried the read stage's."""
    from PIL import Image

    from loft.pipeline.sync import rotate_page

    old_dir = tmp_path / "old"
    new_dir = tmp_path / "new"
    for work_dir in (old_dir, new_dir):
        _work_files(work_dir)
        oriented = work_dir / BATCH / "oriented"
        oriented.mkdir(parents=True)
        Image.new("RGB", (100, 200), "white").save(oriented / PAGE)
    assert rotate_page(BATCH, PAGE, 1, old_dir) is True

    _seed_page(store)
    archive = Archive(MemoryStore())
    export = PageCompatibility(store, new_dir)
    archive.bind_page_service(PageWrites(store), export.write, export.write_rotation)
    assert rotate_page(BATCH, PAGE, 1, new_dir, archive=archive) is True

    old = BatchReadings(old_dir, BATCH)
    new = BatchReadings(new_dir, BATCH)
    old_rows = json.loads(old.rows_path(PAGE).read_text(encoding="utf-8"))
    new_rows = json.loads(new.rows_path(PAGE).read_text(encoding="utf-8"))
    assert {key: value for key, value in new_rows.items() if key != "revision"} == {
        key: value for key, value in old_rows.items() if key != "revision"
    }
    assert new_rows["revision"] == 2
    assert new.words_path(PAGE).read_bytes() == old.words_path(PAGE).read_bytes()
    assert not new.adjustments_path(PAGE).exists()
    assert not new.adjusted_rows_path(PAGE).exists()


def test_the_rotation_exporter_does_not_create_an_empty_words_file(store: Any, tmp_path: Path) -> None:
    """A reading with no persisted words has no words file: an empty one would
    read as "the correction has nothing to group" rather than "the words were
    never read"."""
    with store.change(actor="import") as change:
        change.pages.save(
            PageState(
                page_id=PAGE_ID,
                image_asset_id=PAGE_ID,
                sha256="hash-1",
                revision=1,
                rotation=0,
                category="writing",
                status="rows_pending",
            ),
            reading=RowsReading.from_dict(_reading()),
        )
    PageWrites(store).rotate(PAGE_ID, 90, RowsReading.from_dict({**_reading(), "rotation": 90}), actor="p-editor")
    PageCompatibility(store, tmp_path).write_rotation(PAGE_ID)
    readings = BatchReadings(tmp_path, BATCH)
    assert readings.rows_path(PAGE).exists()
    assert not readings.words_path(PAGE).exists()
