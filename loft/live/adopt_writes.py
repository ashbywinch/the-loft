"""Adoption's write surface — the batch, its scans and its pages (B6a-i).

TECHSPEC/08 §19.4 and REWRITE-PLAN B6a: a scan folder's adoption is one
`Change`. The batch row is the record's adoption state, a scan row is one page
image the adoption registered, and a page row is one image the later stages
work on — the row classify and orient update.

The registry record still owns the grouped boundaries (they move at B6d), so
adoption writes the record as before and the database follows. `sync` replays
every record the database lacks, so a fresh database catches up on the next run
and a crash between the two writes leaves no permanent gap.

A page whose bytes changed is superseded with the new image (status `new`, no
category, no rotation); a page whose bytes did not change keeps its row, so a
pile that gained a page does not reset the pages already read.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

from loft.document.stages import PageStatus
from loft.live.batch_row import BatchState, ScanState, page_id_of
from loft.live.page_row import PageState
from loft.live.protocols import BatchStore
from loft.live.registry import list_batches
from loft.records.batch_record import BatchRecord


class AdoptWrites:
    """The adoption's write surface: one change for the batch, scans and pages."""

    def __init__(self, store: BatchStore) -> None:
        self.store: BatchStore = store

    def register(self, record: BatchRecord, *, actor: str = "adopt") -> bool:
        """Write the adoption's rows; False when they are already current."""
        batch = batch_state_of(record)
        scans = scans_of(record)
        pages = pages_of(record.batch_id, record.pages)
        if self._current(batch, scans, pages):
            return False
        with self.store.change(actor=actor, note=f"adopt {record.batch_id}") as change:
            current = change.batches.get(record.batch_id)
            _ = change.batches.save(batch, scans, base=None if current is None else current.version)
            for page in pages:
                existing = change.pages.get(page.page_id)
                if existing is None:
                    _ = change.pages.save(page)
                elif existing.sha256 != page.sha256:
                    _ = change.pages.save(page, base=existing.revision)
        return True

    def sync(self, registry_dir: Path) -> tuple[str, ...]:
        """Bring the database up to date with every registry record; the ids it wrote."""
        return tuple(record.batch_id for record in list_batches(registry_dir) if self.register(record))

    def _current(self, batch: BatchState, scans: tuple[ScanState, ...], pages: tuple[PageState, ...]) -> bool:
        """Whether the rows already say exactly what this adoption does."""
        stored = self.store.batches.get(batch.batch_id)
        if stored is None or replace(stored, version=batch.version) != batch:
            return False
        if self.store.batches.scans(batch.batch_id) != scans:
            return False
        for page in pages:
            current = self.store.pages.get(page.page_id)
            if current is None or current.sha256 != page.sha256:
                return False
        return True


def batch_state_of(record: BatchRecord) -> BatchState:
    """The registry record's adoption state, as the batch row stores it."""
    return BatchState(
        batch_id=record.batch_id,
        label=record.label,
        source=record.source,
        path=str(record.path),
        status=record.status,
        arrived_at=record.arrived_at,
        started_at=record.started_at,
        started_pid=record.started_pid,
        started_host=record.started_host,
        fingerprint=list(record.fingerprint),
        content_changed=record.content_changed,
    )


def scans_of(record: BatchRecord) -> tuple[ScanState, ...]:
    """One scan per page image, in the record's page order."""
    batch = batch_state_of(record)
    return tuple(
        ScanState.of(batch, page, sha, ordinal) for ordinal, (page, sha) in enumerate(sorted(record.pages.items()))
    )


def pages_of(batch_id: str, pages: Mapping[str, str]) -> tuple[PageState, ...]:
    """One page row per page image, as a fresh adoption leaves it."""
    return tuple(
        PageState(
            page_id=page_id_of(batch_id, page),
            image_asset_id=page_id_of(batch_id, page),
            sha256=sha,
            revision=1,
            rotation=0,
            category="",
            status=PageStatus.NEW.value,
        )
        for page, sha in sorted(pages.items())
    )
