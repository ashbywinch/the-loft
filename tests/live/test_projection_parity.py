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
