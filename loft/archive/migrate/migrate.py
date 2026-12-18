"""migrate."""

from __future__ import annotations

from pathlib import Path

from loft.archive.import_claims import import_claims, planned_openings, planned_openings_from_files
from loft.archive.import_identity import import_identities
from loft.archive.import_items import import_items
from loft.archive.import_pipeline import import_pipeline
from loft.archive.import_reviews import import_reviews
from loft.archive.migrate.migration_run import MigrationRun
from loft.live.store import LiveStore


def migrate(
    store: LiveStore,
    *,
    archive_dir: Path,
    workspace: Path,
    backup_marker: Path,
    dry_run: bool = False,
) -> MigrationRun:
    """Run the importers in the migration's order, then build the search
    projection from the imported rows. The review queue is imported last, from
    the state the four importers just built, so the migrated database carries
    the same work as the file hub."""
    identities = import_identities(store, archive_dir, backup_marker=backup_marker, dry_run=dry_run)
    items = import_items(store, archive_dir, backup_marker=backup_marker, dry_run=dry_run)
    reviews = import_reviews(store, archive_dir, backup_marker=backup_marker, dry_run=dry_run)
    pipeline = import_pipeline(store, workspace, backup_marker=backup_marker, dry_run=dry_run)
    if dry_run:
        planned = tuple(
            opening for opening in planned_openings_from_files(store, archive_dir=archive_dir, workspace=workspace)
        )
    else:
        planned = planned_openings(store)
        _ = import_claims(store)
        store.search.rebuild_now()
    claim_operations = tuple(f"claim {opening.origin_kind} {opening.origin_id}" for opening in planned)
    return MigrationRun(
        identities=identities,
        items=items,
        reviews=reviews,
        pipeline=pipeline,
        claims=claim_operations,
        dry_run=dry_run,
    )
