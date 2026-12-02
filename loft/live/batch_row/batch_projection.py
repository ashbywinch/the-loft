"""BatchProjection."""

from __future__ import annotations

import sqlite3

from loft.live.batch_row.batch_payload import BatchPayload
from loft.live.batch_row.batch_row import BatchRow
from loft.live.batch_row.batch_state import BatchState
from loft.live.batch_row.scan_state import ScanState
from loft.live.errors import StaleVersion
from loft.live.person_row import RowPosition
from loft.live.projection import Projection
from loft.live.tables import BatchesTable, ScansTable


class BatchProjection(Projection[BatchState, BatchesTable]):
    """One connection's batch rows: the reader and the guarded writer."""

    TABLE_CLASS = BatchesTable
    scans_table: ScansTable

    def __init__(self, connection: sqlite3.Connection) -> None:
        super().__init__(connection)
        self.scans_table = ScansTable(connection)

    def get(self, batch_id: str) -> BatchState | None:
        row = self.table.select(batch_id)
        return None if row is None else BatchRow.from_row(row)

    def scans(self, batch_id: str) -> tuple[ScanState, ...]:
        rows = self.scans_table.for_batch(batch_id)
        return tuple(
            ScanState(
                scan_id=row["scan_id"],
                batch_id=row["batch_id"],
                page_id=row["page_id"],
                sha256=row["sha256"],
                path=row["path"],
                ordinal=row["ordinal"],
                created_at=row["created_at"] or "",
            )
            for row in rows
        )

    def write(self, bundle: BatchPayload, position: RowPosition, *, base: int | None) -> None:
        """Write the batch row and replace its scans.

        Runs inside the caller's transaction — `Batches.save`'s change or
        `LiveStore.rebuild_pipeline`'s BEGIN IMMEDIATE — so a failed scan
        insert rolls back the delete and the batch upsert with it. The
        projection is the row-mapping half of the collection, not a public
        write path; it is public only because the rebuild reaches it before
        the collection base lands."""
        values = BatchRow.to_values(bundle.batch, position)
        if not self.table.upsert(values, base=base):
            raise StaleVersion(current=self.get(bundle.batch.batch_id), base=base)
        self.scans_table.clear_for_batch(bundle.batch.batch_id)
        for scan in bundle.scans:
            self.scans_table.insert(
                (scan.scan_id, scan.batch_id, scan.page_id, scan.sha256, scan.path, scan.ordinal, scan.created_at)
            )
