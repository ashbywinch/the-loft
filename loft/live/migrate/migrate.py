"""migrate."""

from __future__ import annotations

from pathlib import Path

from loft.live.import_identity import import_identities
from loft.live.import_items import import_items
from loft.live.import_pipeline import import_pipeline
from loft.live.import_reviews import import_reviews
from loft.live.migrate.migration_run import MigrationRun
from loft.live.store import LiveStore


def migrate(
    store: LiveStore,
    *,
    archive_dir: Path,
    workspace: Path,
    backup_marker: Path,
    dry_run: bool = False,
) -> MigrationRun:
    """Run the four importers in the migration's order, then build the search
    projection from the imported rows."""
    run = MigrationRun(
        identities=import_identities(store, archive_dir, backup_marker=backup_marker, dry_run=dry_run),
        items=import_items(store, archive_dir, backup_marker=backup_marker, dry_run=dry_run),
        reviews=import_reviews(store, archive_dir, backup_marker=backup_marker, dry_run=dry_run),
        pipeline=import_pipeline(store, workspace, backup_marker=backup_marker, dry_run=dry_run),
        dry_run=dry_run,
    )
    if not dry_run:
        store.search.rebuild_now()
    return run
