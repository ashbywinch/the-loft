"""B6a-ii — the chain's classify and orient run through the bound stage surface.

The stages keep their decisions (which pages are stale, when the image marks
the stage done); what moves is where the answer is written. These pin that the
chain calls the surface with the classifier's categories and the model's
rotations, that a page the database already classifies is not classified again,
and that the rotation row is written before the turned image.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, override

import pytest
from PIL import Image

from loft.document.word import Word
from loft.live.protocols import StageSurface
from loft.live.registry import load_batch
from loft.pipeline.chain import BatchRun, Classification
from loft.pipeline.detect.reader import Reading
from loft.pipeline.model.token_usage import TokenUsage
from loft.pipeline.model.vlm_answer import VlmAnswer
from loft.pipeline.transcribe.printed import TranscriptRead
from loft.pipeline.transcribe.row_texts import RowRead, RowTexts
from loft.records.boundary import Boundary
from loft.records.page_classification import PageClassification
from loft.records.rows_reading import Correction, RowsReading

BATCH = "adopt-0001"


class _Stages(StageSurface):
    """The bound surface's record: what the chain asked it to write, and the
    live rows it reads back."""

    def __init__(self, categories: dict[str, str] | None = None) -> None:
        self.classified: dict[str, str] = dict(categories or {})
        self.oriented: dict[str, int] = {}
        self.reads: list[tuple[str, RowsReading]] = []
        self.groups: list[tuple[str, list[Boundary]]] = []
        self.directs: list[tuple[str, RowsReading, str]] = []
        self.readings: dict[str, RowsReading] = {}
        self.corrections: dict[str, Correction] = {}
        self.texts: dict[str, str] = {}
        self.grouped_rows: bool = False
        self.restarts: list[str] = []

    @override
    def categories(self, batch_id: str) -> dict[str, str]:
        return dict(self.classified)

    @override
    def rotations(self, batch_id: str) -> dict[str, int]:
        return dict(self.oriented)

    @override
    def reading(self, batch_id: str, page: str) -> RowsReading | None:
        return self.readings.get(page)

    @override
    def correction(self, batch_id: str, page: str) -> Correction | None:
        return self.corrections.get(page)

    @override
    def page_text(self, batch_id: str, page: str) -> str | None:
        return self.texts.get(page)

    @override
    def grouped(self, batch_id: str) -> bool:
        return self.grouped_rows

    @override
    def has_direct_read(self, batch_id: str, page: str) -> bool:
        reading = self.readings.get(page)
        return reading is not None and any(line.get("box_source") == "direct" for line in reading.lines)

    @override
    def restart(self, batch_id: str) -> None:
        self.restarts.append(batch_id)
        self.classified = {}
        self.oriented = {}
        self.readings = {}
        self.corrections = {}
        self.grouped_rows = False

    @override
    def classify(self, batch_id: str, categories: Mapping[str, str]) -> dict[str, Any]:
        self.classified.update(categories)
        return {name: {"kind": kind} for name, kind in self.classified.items()}

    @override
    def orient(self, batch_id: str, rotations: Mapping[str, int]) -> None:
        self.oriented.update(rotations)

    @override
    def read(self, batch_id: str, page: str, reading: RowsReading) -> None:
        self.reads.append((page, reading))
        self.readings[page] = reading

    @override
    def group(self, batch_id: str, boundaries: Sequence[Boundary]) -> None:
        self.groups.append((batch_id, list(boundaries)))
        self.grouped_rows = True

    @override
    def direct(self, batch_id: str, page: str, reading: RowsReading, *, kind: str) -> None:
        self.directs.append((page, reading, kind))
        self.readings[page] = reading


def _stored_reading(page: str, *, corrected: str = "", words: tuple[Word, ...] = ()) -> RowsReading:
    """A page's reading as the live rows already hold it."""
    return RowsReading(
        page=page,
        width=40,
        height=40,
        corrected=corrected,
        lines=[
            {
                "index": 0,
                "text": "already read",
                "box": [0, 0, 40, 10],
                "orientation": 0,
                "box_source": "reader",
                "words": [0],
            }
        ],
        words=words,
    )


def _direct_reading(page: str) -> RowsReading:
    """A page read in one call (printed prose or a form), as the rows hold it."""
    return RowsReading(
        page=page,
        width=40,
        height=40,
        lines=[
            {
                "index": 0,
                "text": "printed",
                "box": [],
                "orientation": 0,
                "box_source": "direct",
                "words": [],
            }
        ],
    )


def _oriented(tmp_path: Path) -> None:
    oriented = tmp_path / "work" / BATCH / "oriented"
    oriented.mkdir(parents=True, exist_ok=True)
    Image.new("L", (40, 40), 255).save(oriented / "p1.jpg")


def _pile(tmp_path: Path) -> tuple[Path, Path]:
    folder = tmp_path / "pile"
    folder.mkdir()
    for name in ("p1.jpg", "p2.jpg"):
        Image.new("RGB", (60, 40), (255, 255, 255)).save(folder / name)
    registry = tmp_path / "registry"
    registry.mkdir()
    record = {
        "batch_id": BATCH,
        "path": str(folder),
        "status": "pending",
        "arrived_at": "2026-12-03T10:00:00+00:00",
        "pages": {"p1.jpg": "hash-1", "p2.jpg": "hash-2"},
        "fingerprint": ["hash-1", "hash-2"],
    }
    _ = (registry / f"{BATCH}.json").write_text(json.dumps(record), encoding="utf-8")
    return folder, registry


def _run(
    tmp_path: Path,
    stages: _Stages | None,
    *,
    classifier: Any = None,
    rotation: Any = None,
) -> tuple[BatchRun, Path]:
    folder, registry = _pile(tmp_path)
    run = BatchRun(
        BATCH,
        work_dir=tmp_path / "work",
        registry_dir=registry,
        archive_dir=tmp_path / "archive",
        stages=stages,
        classifier=classifier or (lambda _page: PageClassification("handwriting")),
        rotation=rotation or (lambda _page: 90),
    )
    return run, folder


def test_classify_writes_the_models_categories(tmp_path: Path) -> None:
    stages = _Stages()
    run, folder = _run(tmp_path, stages)

    classification = run.classify_pages([folder / "p1.jpg", folder / "p2.jpg"])

    assert stages.classified == {"p1.jpg": "handwriting", "p2.jpg": "handwriting"}
    assert classification.classify == {"p1.jpg": {"kind": "handwriting"}, "p2.jpg": {"kind": "handwriting"}}
    assert classification.text_pages == ["p1.jpg", "p2.jpg"]


def test_the_bound_stage_fills_the_database_before_trusting_the_file(tmp_path: Path) -> None:
    """A classify file the database does not back is stale: with the surface
    bound, the stage fills the rows instead of reusing the file alone."""
    stages = _Stages()
    run, folder = _run(tmp_path, stages)
    work = tmp_path / "work" / BATCH
    work.mkdir(parents=True)
    _ = (work / "classify.json").write_text(json.dumps({"p1.jpg": {"kind": "printed"}}), encoding="utf-8")

    classification = run.classify_pages([folder / "p1.jpg", folder / "p2.jpg"])

    assert stages.classified == {"p1.jpg": "handwriting", "p2.jpg": "handwriting"}
    assert classification.classify["p1.jpg"] == {"kind": "handwriting"}


def test_a_page_the_database_already_classifies_is_not_asked_again(tmp_path: Path) -> None:
    stages = _Stages({"p1.jpg": "printed"})
    asked: list[str] = []

    def classifier(page: Path) -> PageClassification:
        asked.append(page.name)
        return PageClassification("handwriting")

    run, folder = _run(tmp_path, stages, classifier=classifier)

    classification = run.classify_pages([folder / "p1.jpg", folder / "p2.jpg"])

    assert asked == ["p2.jpg"]
    assert stages.classified == {"p1.jpg": "printed", "p2.jpg": "handwriting"}
    assert classification.classify["p1.jpg"] == {"kind": "printed"}


def _page_reading() -> Reading:
    """A one-row page as the reader hands it over."""
    return Reading(
        lines=[{"index": 0, "text": "", "box": [0, 0, 40, 10], "orientation": 0, "box_source": "reader", "words": [0]}],
        words=[Word(1.0, 1.0, 9.0, 9.0, line=0, baseline=9.0, waistline=1.0)],
        width=40,
        height=40,
    )


def test_a_page_read_writes_through_the_surface(tmp_path: Path) -> None:
    stages = _Stages()
    run, folder = _run(tmp_path, stages)
    oriented = tmp_path / "work" / BATCH / "oriented"
    oriented.mkdir(parents=True)
    Image.new("L", (40, 40), 255).save(oriented / "p1.jpg")

    run.read_pages(
        ["p1.jpg"],
        _reading=lambda _image: _page_reading(),
        _rows_text=lambda _image, _out: RowTexts(rows={1: RowRead(text="the model read this row")}),
    )

    [(page, reading)] = stages.reads
    assert page == "p1.jpg"
    assert reading.lines[0]["text"] == "the model read this row"
    assert not (tmp_path / "work" / BATCH / "ocr-guess" / "p1.rows.json").exists()


def test_a_direct_read_writes_one_row_per_line_without_geometry(tmp_path: Path) -> None:
    stages = _Stages()
    run, _folder = _run(tmp_path, stages)

    def fake(_image: Path) -> TranscriptRead:
        return TranscriptRead(
            "Line one\n\nLine three",
            VlmAnswer("raw", TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2)),
        )

    run.printed_pages(["p1.jpg"], _transcribe=fake)

    [(page, reading, kind)] = stages.directs
    assert (page, kind) == ("p1.jpg", "printed")
    assert [line["text"] for line in reading.lines] == ["Line one", "", "Line three"]
    assert all(line["box"] == [] for line in reading.lines)
    assert not (tmp_path / "work" / BATCH / "ocr-guess" / "p1.txt").exists()


def test_grouping_writes_through_the_surface(tmp_path: Path) -> None:
    stages = _Stages()
    run, _folder = _run(tmp_path, stages)
    record = load_batch(BATCH, tmp_path / "registry")
    classification = Classification({"p1.jpg": {"kind": "handwriting"}}, ["p1.jpg"], [])

    def client(_system: str, _user: str) -> str:
        return json.dumps(
            {
                "pages": [
                    {
                        "page": "p1.jpg",
                        "text": "",
                        "starts_document": True,
                        "ends_document": True,
                        "greeting": "Dear Mum",
                        "signoff": "Yours",
                    }
                ]
            }
        )

    run.write_boundaries(classification, record, client)

    [(batch_id, boundaries)] = stages.groups
    assert batch_id == BATCH
    assert boundaries[0].pages[0] == "p1.jpg"
    assert boundaries[0].greeting == "Dear Mum"
    assert not (tmp_path / "work" / BATCH / "ocr-guess" / "boundaries.json").exists()


def test_orient_writes_the_rotations_before_the_images(tmp_path: Path) -> None:
    stages = _Stages()
    run, folder = _run(tmp_path, stages)

    run.orient_pages(["p1.jpg"], folder)

    assert stages.oriented == {"p1.jpg": 90}
    assert (tmp_path / "work" / BATCH / "oriented" / "p1.jpg").is_file()


def test_the_bound_read_takes_its_existing_reading_from_the_rows(tmp_path: Path) -> None:
    """A page whose reading the live store already holds is not read again —
    the read's input is the reading row, not `rows.json` in the work tree."""
    stages = _Stages({"p1.jpg": "handwriting"})
    stages.readings["p1.jpg"] = _stored_reading("p1.jpg")
    run, _folder = _run(tmp_path, stages)
    _oriented(tmp_path)

    def vision(_image: Image.Image) -> Reading:
        raise AssertionError("the page is already read in the rows: the reader must not run again")

    run.read_pages(["p1.jpg"], _reading=vision)

    assert stages.reads == []
    assert not (tmp_path / "work" / BATCH / "ocr-guess" / "p1.rows.json").exists()


def test_a_bound_correction_is_read_against_the_stored_lines(tmp_path: Path) -> None:
    """The drawn lines come from the page's `row_adjustments` blob, and the
    re-read carries that blob's sha — not a file's — as the reading's correction."""
    word = Word(1.0, 1.0, 9.0, 9.0, line=0, baseline=9.0, waistline=1.0)
    stages = _Stages({"p1.jpg": "handwriting"})
    stages.readings["p1.jpg"] = _stored_reading("p1.jpg", words=(word,))
    drawn = json.dumps({"lines": [[[0.0, 0.125], [1.0, 0.125]]]}).encode("utf-8")
    drawn_sha = hashlib.sha256(drawn).hexdigest()
    stages.corrections["p1.jpg"] = Correction(drawn_sha, drawn)
    run, _folder = _run(tmp_path, stages)
    _oriented(tmp_path)
    calls: list[int] = []

    def corrected(_image: Path, rows: list[Any], _out: Path) -> RowTexts:
        calls.append(len(rows))
        return RowTexts(rows={row.number: RowRead(text=f"corrected {row.number}") for row in rows})

    run.read_pages(["p1.jpg"], _corrected_text=corrected)

    assert calls == [1]  # the page was re-read once, against the stored line
    [(page, reading)] = stages.reads
    assert page == "p1.jpg"
    assert reading.corrected == drawn_sha
    assert reading.revision == 2
    assert reading.lines[0]["box_source"] == "rows-adjusted"
    assert reading.lines[0]["text"] == "corrected 1"


def test_grouping_reads_the_page_text_from_the_rows(tmp_path: Path) -> None:
    """The boundary model works from each page's text as the rows hold it,
    blank lines kept — the work tree's `ocr-guess/*.txt` is not the input."""
    stages = _Stages({"p1.jpg": "handwriting"})
    stages.texts["p1.jpg"] = "DEAR MUM"
    run, _folder = _run(tmp_path, stages)
    record = load_batch(BATCH, tmp_path / "registry")
    classification = Classification({"p1.jpg": {"kind": "handwriting"}}, ["p1.jpg"], [])
    seen: list[str] = []

    def client(_system: str, user: str) -> str:
        seen.append(user)
        return json.dumps(
            {"pages": [{"page": "p1.jpg", "text": "DEAR MUM", "starts_document": True, "ends_document": True}]}
        )

    run.write_boundaries(classification, record, client)

    assert seen and "DEAR MUM" in seen[0]


def test_rows_pages_takes_a_direct_read_from_the_rows_not_the_marker(tmp_path: Path) -> None:
    """A page already read directly is not sent through the row chain, and the
    answer is the reading's `box_source` — no marker file is consulted."""
    stages = _Stages({"p1.jpg": "handwriting", "p2.jpg": "handwriting"})
    stages.readings["p1.jpg"] = _direct_reading("p1.jpg")
    stages.readings["p2.jpg"] = _stored_reading("p2.jpg")
    run, _folder = _run(tmp_path, stages)
    classification = Classification(
        {"p1.jpg": {"kind": "handwriting"}, "p2.jpg": {"kind": "handwriting"}},
        ["p1.jpg", "p2.jpg"],
        [],
    )

    assert run.rows_pages(classification) == ["p2.jpg"]
    assert not (tmp_path / "work" / BATCH / "ocr-guess").exists()


def test_a_direct_read_in_the_rows_is_not_paid_for_again(tmp_path: Path) -> None:
    stages = _Stages({"p1.jpg": "printed"})
    stages.readings["p1.jpg"] = _direct_reading("p1.jpg")
    run, _folder = _run(tmp_path, stages)

    def transcribe(_image: Path) -> TranscriptRead:
        raise AssertionError("the page is already read directly in the rows: the vision call must not run")

    run.printed_pages(["p1.jpg"], _transcribe=transcribe)

    assert stages.directs == []


def test_a_content_changed_pile_asks_the_surface_to_restart(tmp_path: Path) -> None:
    """A pile whose bytes changed restarts every stage: bound, the surface owns
    the rows and their exports and the chain only consumes the flag."""
    stages = _Stages({"p1.jpg": "handwriting"})
    run, _folder = _run(tmp_path, stages)
    record = load_batch(BATCH, tmp_path / "registry")
    record.content_changed = True

    assert run.restart_if_changed(record) is True

    assert stages.restarts == [BATCH]
    restarted = load_batch(BATCH, tmp_path / "registry")
    assert restarted.content_changed is False
    assert run.restart_if_changed(restarted) is False  # an unchanged pile does nothing


def test_an_unbound_content_changed_pile_removes_the_work_outputs(tmp_path: Path) -> None:
    """Unbound, the work files ARE the stage state: removing them is the restart."""
    run, _folder = _run(tmp_path, None)
    work = tmp_path / "work" / BATCH
    (work / "ocr-guess").mkdir(parents=True)
    (work / "oriented").mkdir()
    (work / "oriented" / "p1.jpg").write_bytes(b"stale")
    (work / "classify.json").write_text("{}", encoding="utf-8")
    record = load_batch(BATCH, tmp_path / "registry")
    record.content_changed = True

    assert run.restart_if_changed(record) is True

    assert not (work / "classify.json").exists()
    assert not (work / "oriented").exists()
    assert not (work / "ocr-guess").exists()
    assert load_batch(BATCH, tmp_path / "registry").content_changed is False


def test_a_failed_row_write_leaves_no_turned_image(tmp_path: Path) -> None:
    class _Failing(_Stages):
        @override
        def orient(self, batch_id: str, rotations: Mapping[str, int]) -> None:
            raise RuntimeError("the database is down")

    run, folder = _run(tmp_path, _Failing())

    with pytest.raises(RuntimeError):
        run.orient_pages(["p1.jpg"], folder)
    assert not (tmp_path / "work" / BATCH / "oriented" / "p1.jpg").exists()
