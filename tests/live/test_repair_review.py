"""Recover orphan work directories into the registry and live review rows."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from loft.archive.repair_review import RepairError, orphan_work_batches, repair_review
from loft.live.backup import BackupMarkerError
from loft.live.review_batches import batch_reviews
from loft.live.store import LiveStore

BATCH = "adopt-20261218-182718-112273"


def _fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    workspace = tmp_path / "workspace"
    registry = workspace / "registry"
    work = workspace / "work"
    scan = tmp_path / "scans" / "pile"
    for folder in (registry, work, scan):
        folder.mkdir(parents=True)
    Image.new("RGB", (40, 60), "white").save(scan / "page-01.jpg")
    batch = work / BATCH
    (batch / "oriented").mkdir(parents=True)
    Image.new("RGB", (40, 60), "white").save(batch / "oriented" / "page-01.jpg")
    (batch / "classify.json").write_text(json.dumps({"page-01.jpg": {"kind": "handwriting"}}), encoding="utf-8")
    (batch / "ocr-guess").mkdir()
    (batch / "ocr-guess" / "boundaries.json").write_text(
        json.dumps([{"pages": ["page-01.jpg"], "greeting": None, "signoff": None}]), encoding="utf-8"
    )
    reading = {
        "page": "page-01.jpg",
        "width": 40,
        "height": 60,
        "rotation": 0,
        "revision": 1,
        "lines": [{"index": 0, "text": "one line", "box": [1, 2, 20, 10], "orientation": 0}],
        "words": [],
    }
    (batch / "ocr-guess" / "page-01.rows.json").write_text(json.dumps(reading), encoding="utf-8")
    marker = tmp_path / "marker.json"
    marker.write_text(json.dumps({"verified": True}), encoding="utf-8")
    return workspace, scan, marker, batch


def test_an_orphan_work_batch_is_reconstructed_from_its_scan_folder(tmp_path: Path) -> None:
    workspace, scan, marker, batch = _fixture(tmp_path)
    recovered = orphan_work_batches(workspace / "registry", workspace / "work", scan.parent)
    assert [item.batch_id for item in recovered] == [BATCH]
    record = recovered[0].record
    assert record.path == scan
    assert record.status == "review"
    assert record.arrived_at == "2026-12-18T18:27:18+00:00"
    assert record.pages == {"page-01.jpg": hashlib.sha256((scan / "page-01.jpg").read_bytes()).hexdigest()}
    assert record.boundaries is not None and record.boundaries[0].pages == ["page-01.jpg"]
    assert batch.is_dir()

    store = LiveStore.in_memory(app_version="test")
    try:
        report = repair_review(store, workspace=workspace, scan_area=scan.parent, backup_marker=marker)
        assert [item.batch_id for item in report.recovered] == [BATCH]
        assert (workspace / "registry" / f"{BATCH}.json").is_file()
        assert store.batches.get(BATCH) is not None
        assert store.documents.get(f"{BATCH}/doc-1") is not None
        review = batch_reviews(store)[0]
        assert review.pages_pending == ("page-01.jpg",)
        assert review.documents_ready == ()
    finally:
        store.close()


def test_repair_is_dry_runnable_and_needs_a_verified_backup_marker(tmp_path: Path) -> None:
    workspace, scan, marker, _batch = _fixture(tmp_path)
    marker.write_text(json.dumps({"verified": False}), encoding="utf-8")
    store = LiveStore.in_memory(app_version="test")
    try:
        with pytest.raises(BackupMarkerError, match="not verified"):
            repair_review(store, workspace=workspace, scan_area=scan.parent, backup_marker=marker)
        marker.write_text(json.dumps({"verified": True}), encoding="utf-8")
        report = repair_review(store, workspace=workspace, scan_area=scan.parent, backup_marker=marker, dry_run=True)
        assert report.dry_run is True
        assert not (workspace / "registry" / f"{BATCH}.json").exists()
        assert store.batches.get(BATCH) is None
    finally:
        store.close()


def test_an_ambiguous_scan_folder_is_refused(tmp_path: Path) -> None:
    workspace, scan, _marker, _batch = _fixture(tmp_path)
    twin = tmp_path / "scans" / "twin"
    twin.mkdir()
    Image.new("RGB", (40, 60), "black").save(twin / "page-01.jpg")
    with pytest.raises(RepairError, match="ambiguous"):
        orphan_work_batches(workspace / "registry", workspace / "work", scan.parent)
