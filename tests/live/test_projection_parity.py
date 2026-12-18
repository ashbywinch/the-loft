"""B7's parity gate: the published JSON from the database equals the archive's.

Runs only under `make verify` (`-m archive`); CI has no archive. The real
archive is migrated into a scratch database and the projection is derived from
both sources — the file archive and the live store's view — and every published
file is compared. Zero differences is what lets the reads flip.
"""

# lucidlint: ignore-file fakefs the check reads the real archive and writes a real
# SQLite database — C-level I/O, the testing standard's real-FS exception.

from __future__ import annotations

import json
from pathlib import Path

import pytest

from loft.archive.archive import Archive
from loft.archive.export.archive_view import ArchiveView
from loft.archive.migrate import migrate
from loft.archive.projection import asset_contents, projection_differences, projection_json, resolved_items
from loft.live.file_store import DiskStore
from loft.live.store import LiveStore
from loft.records.loft_paths import LoftPaths


@pytest.mark.archive
@pytest.mark.skipif(not (LoftPaths.ARCHIVE_DIR / "people.json").exists(), reason="archive not mounted")
def test_the_database_projection_equals_the_file_projection(tmp_path: Path) -> None:
    marker = tmp_path / "backup.json"
    _ = marker.write_text(json.dumps({"verified": True}), encoding="utf-8")
    store = LiveStore.create(tmp_path / "loft.db", app_version="test")
    try:
        _ = migrate(
            store,
            archive_dir=LoftPaths.ARCHIVE_DIR,
            workspace=LoftPaths.WORKSPACE,
            backup_marker=marker,
        )
        archive = Archive(DiskStore(LoftPaths.ARCHIVE_DIR))
        view = ArchiveView(store, archive)
        from_file = projection_json(archive)
        from_db = projection_json(view)
        assets_file = asset_contents(archive, resolved_items(archive))
        assets_db = asset_contents(view, resolved_items(view))
    finally:
        store.close()

    differing = projection_differences(from_file, from_db)
    assert differing == [], f"the database projection differs: {differing}"
    assert {assets.item_id: assets.files for assets in assets_file} == {
        assets.item_id: assets.files for assets in assets_db
    }, "the database's asset catalog differs from the archive's"


def test_projection_differences_compare_published_json_semantically() -> None:
    """Key order and omitted empty defaults are not differences; missing
    per-place people is."""
    left = {"index.json": '{"items": [{"id": "x", "places": [{"id": "pl-a", "people": ["p-a"]}], "sensitive": false}]}'}
    right = {
        "index.json": ('{"items": [{"id": "x", "places": [{"id": "pl-a", "status": "confirmed", "people": ["p-a"]}]}]}')
    }
    assert projection_differences(left, right) == []
    right["index.json"] = '{"items": [{"id": "x", "places": [{"id": "pl-a", "status": "confirmed"}]}]}'
    assert projection_differences(left, right) == ["index.json"]


def _migrated_for_parity(tmp_path: Path) -> tuple[Path, LiveStore]:
    from tests.live.test_migrate import _fixture

    archive, workspace, marker = _fixture(tmp_path)
    store = LiveStore.create(tmp_path / "loft.db", app_version="test")
    migrate(store, archive_dir=archive, workspace=workspace, backup_marker=marker)
    return archive, store


def test_parity_passes_when_the_review_state_matches_the_workspace(tmp_path: Path) -> None:
    from loft.cli.parity import check_parity

    archive, store = _migrated_for_parity(tmp_path)
    try:
        assert check_parity(Archive(DiskStore(archive)), store) == 0
    finally:
        store.close()


def test_parity_catches_a_document_claim_before_the_row_check(tmp_path: Path) -> None:
    from loft.cli.parity import check_parity
    from loft.live.claim_row import ClaimOpening

    archive, store = _migrated_for_parity(tmp_path)
    try:
        with store.change(actor="test") as change:
            _ = change.claims.open_claim(
                ClaimOpening("document", "batch-1/doc-1", "document", "batch-1/doc-1", "disposition", "early")
            )
        assert check_parity(Archive(DiskStore(archive)), store) == 1
    finally:
        store.close()


def test_parity_catches_a_ready_page_the_database_missed(tmp_path: Path) -> None:
    from loft.cli.parity import check_parity

    archive, store = _migrated_for_parity(tmp_path)
    try:
        guess = tmp_path / "workspace" / "work" / "batch-1" / "ocr-guess"
        (guess / "page-01.row-adjustments.json").write_text('{"lines": []}\n', encoding="utf-8")
        (guess / "page-01.rows-adjusted.json").write_text('{"rows": []}\n', encoding="utf-8")
        assert check_parity(Archive(DiskStore(archive)), store) == 1
    finally:
        store.close()


def test_parity_catches_direct_read_text_the_database_missed(tmp_path: Path) -> None:
    from loft.cli.parity import check_parity

    archive, store = _migrated_for_parity(tmp_path)
    try:
        (tmp_path / "workspace" / "work" / "batch-1" / "classify.json").write_text(
            json.dumps({"page-01.jpg": {"kind": "printed"}}), encoding="utf-8"
        )
        guess = tmp_path / "workspace" / "work" / "batch-1" / "ocr-guess"
        (guess / "page-01.printed.json").write_text(json.dumps({"page": "page-01.jpg", "chars": 5}), encoding="utf-8")
        (guess / "page-01.txt").write_text("Hello\n", encoding="utf-8")
        assert check_parity(Archive(DiskStore(archive)), store) == 1
    finally:
        store.close()
