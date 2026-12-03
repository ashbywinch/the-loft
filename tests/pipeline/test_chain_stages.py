"""B6a-ii — the chain's classify and orient run through the bound stage surface.

The stages keep their decisions (which pages are stale, when the image marks
the stage done); what moves is where the answer is written. These pin that the
chain calls the surface with the classifier's categories and the model's
rotations, that a page the database already classifies is not classified again,
and that the rotation row is written before the turned image.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, override

import pytest
from PIL import Image

from loft.live.protocols import StageSurface
from pipeline.chain import BatchRun
from pipeline.page_classification import PageClassification

BATCH = "adopt-0001"


class _Stages(StageSurface):
    """The bound surface's record: what the chain asked it to write."""

    def __init__(self, categories: dict[str, str] | None = None) -> None:
        self.classified: dict[str, str] = dict(categories or {})
        self.oriented: dict[str, int] = {}

    @override
    def categories(self, batch_id: str) -> dict[str, str]:
        return dict(self.classified)

    @override
    def classify(self, batch_id: str, categories: Mapping[str, str]) -> dict[str, Any]:
        self.classified.update(categories)
        return {name: {"kind": kind} for name, kind in self.classified.items()}

    @override
    def orient(self, batch_id: str, rotations: Mapping[str, int]) -> None:
        self.oriented.update(rotations)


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
    stages: _Stages,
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


def test_orient_writes_the_rotations_before_the_images(tmp_path: Path) -> None:
    stages = _Stages()
    run, folder = _run(tmp_path, stages)

    run.orient_pages(["p1.jpg"], folder)

    assert stages.oriented == {"p1.jpg": 90}
    assert (tmp_path / "work" / BATCH / "oriented" / "p1.jpg").is_file()


def test_a_failed_row_write_leaves_no_turned_image(tmp_path: Path) -> None:
    class _Failing(_Stages):
        @override
        def orient(self, batch_id: str, rotations: Mapping[str, int]) -> None:
            raise RuntimeError("the database is down")

    run, folder = _run(tmp_path, _Failing())

    with pytest.raises(RuntimeError):
        run.orient_pages(["p1.jpg"], folder)
    assert not (tmp_path / "work" / BATCH / "oriented" / "p1.jpg").exists()
