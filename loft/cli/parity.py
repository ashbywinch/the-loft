"""B7's read-parity gate — the database projection against the file archive."""

from __future__ import annotations

from loft.archive.archive import Archive
from loft.archive.export.archive_view import ArchiveView
from loft.archive.projection import (
    asset_contents,
    asset_differences,
    projection_differences,
    projection_json,
    resolved_items,
)
from loft.live.store import LiveStore


def check_parity(archive: Archive, store: LiveStore) -> int:
    """Print the differing published files and assets; 0 when they are equal."""
    view = ArchiveView(store, archive)
    files_from_file = projection_json(archive)
    files_from_db = projection_json(view)
    assets_from_file = asset_contents(archive, resolved_items(archive))
    assets_from_db = asset_contents(view, resolved_items(view))
    differing = projection_differences(files_from_file, files_from_db)
    for name in differing:
        print(f"parity: {name} differs")
    asset_diffs = asset_differences(assets_from_file, assets_from_db)
    for name in asset_diffs:
        print(f"parity: {name} differs")
    if differing or asset_diffs:
        print(f"parity: {len(differing)} file(s) and {len(asset_diffs)} asset(s) differ — the flip is not ready")
        return 1
    count = sum(len(assets.files) for assets in assets_from_file)
    print(f"parity: {len(files_from_file)} file(s) and {count} asset(s) equal — the database is ready to read")
    return 0
