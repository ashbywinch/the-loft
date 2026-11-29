"""Batches."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING

from loft.live.batch_row import BatchBundle, BatchProjection, BatchState, ScanState
from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.person_row import RowPosition

if TYPE_CHECKING:
    from loft.live.change import Change

from loft.live.batches.batch_payload import batch_payload


class Batches:
    """The batch collection: read through the store, write through a change."""

    def __init__(self, connection: sqlite3.Connection, change: Change | None = None) -> None:
        self.projection: BatchProjection = BatchProjection(connection)
        self.change: Change | None = change

    # -- reads -------------------------------------------------------------

    def get(self, batch_id: str) -> BatchState | None:
        return self.projection.get(batch_id)

    def all(self) -> tuple[BatchState, ...]:
        rows = self.projection.connection.execute("SELECT batch_id FROM batches ORDER BY batch_id").fetchall()
        return tuple(self.require(row["batch_id"]) for row in rows)

    def require(self, batch_id: str) -> BatchState:
        batch = self.get(batch_id)
        if batch is None:
            raise NotFound(f"no batch {batch_id}")
        return batch

    def scans(self, batch_id: str) -> tuple[ScanState, ...]:
        return self.projection.scans(batch_id)

    # -- writes ------------------------------------------------------------

    def save(
        self, batch: BatchState, scans: tuple[ScanState, ...] | None = None, *, base: int | None = None
    ) -> BatchState:
        """Write a create (base None) or a supersede, version-checked. A save
        that passes no scans keeps the batch's own: a status-only supersede
        never erases the pages the manifest's image leg reads."""
        change = self.change
        if change is None:
            raise Conflict("batches.save needs a change")
        current = self.get(batch.batch_id)
        if base is None:
            if current is not None:
                raise Conflict(f"batch {batch.batch_id} exists")
            event_type = "created"
            version = 1
        else:
            if current is None:
                raise NotFound(f"no batch {batch.batch_id}")
            if current.version != base:
                raise StaleVersion(current=current, base=base)
            event_type = "superseded"
            version = base + 1
        if scans is None:
            scans = self.scans(batch.batch_id) if current is not None else ()
        payload = batch_payload(batch, scans)
        event = change.append(
            entity_kind="batch",
            entity_id=batch.batch_id,
            event_type=event_type,
            entity_version=version,
            payload=payload,
        )
        saved = replace(batch, version=version)
        self.projection.write(
            BatchBundle(batch=saved, scans=scans),
            RowPosition(
                version=version,
                event_no=event["event_no"],
                event_seq=event["seq"],
                updated_at=event["recorded_at"],
            ),
            base=base,
        )
        return saved
