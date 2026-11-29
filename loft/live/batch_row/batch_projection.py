"""BatchProjection."""

from __future__ import annotations

import sqlite3

from loft.live.batch_row.batch_bundle import BatchBundle
from loft.live.batch_row.batch_row import BatchRow
from loft.live.batch_row.batch_state import BatchState
from loft.live.batch_row.scan_state import ScanState
from loft.live.errors import StaleVersion
from loft.live.person_row import RowPosition


class BatchProjection:
    """One connection's batch rows: the reader and the guarded writer."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection: sqlite3.Connection = connection

    def current_version(self, batch_id: str) -> int | None:
        row = self.connection.execute("SELECT version FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
        return None if row is None else int(row["version"])

    def get(self, batch_id: str) -> BatchState | None:
        row = self.connection.execute("SELECT * FROM batches WHERE batch_id = ?", (batch_id,)).fetchone()
        return None if row is None else BatchRow.from_row(row)

    def scans(self, batch_id: str) -> tuple[ScanState, ...]:
        rows = self.connection.execute(
            """SELECT scan_id, batch_id, page_id, sha256, path, ordinal, created_at
               FROM scans WHERE batch_id = ? ORDER BY ordinal""",
            (batch_id,),
        ).fetchall()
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

    def write(self, bundle: BatchBundle, position: RowPosition, *, base: int | None) -> None:
        """Write the batch row and replace its scans.

        Runs inside the caller's transaction — `Batches.save`'s change or
        `LiveStore.rebuild_pipeline`'s BEGIN IMMEDIATE — so a failed scan
        insert rolls back the delete and the batch upsert with it. The
        projection is the row-mapping half of the collection, not a public
        write path; it is public only because the rebuild reaches it before
        the collection base lands."""
        values = BatchRow.to_values(bundle.batch, position)
        placeholders = ", ".join("?" for _ in values)
        assignments = ", ".join(f"{column} = excluded.{column}" for column in BatchRow.COLUMNS if column != "batch_id")
        cursor = self.connection.execute(
            f"""INSERT INTO batches ({", ".join(BatchRow.COLUMNS)}) VALUES ({placeholders})
                ON CONFLICT (batch_id) DO UPDATE SET {assignments}
                WHERE batches.version IS ?""",
            (*values, base),
        )
        if cursor.rowcount == 0:
            raise StaleVersion(current=self.get(bundle.batch.batch_id), base=base)
        self.connection.execute("DELETE FROM scans WHERE batch_id = ?", (bundle.batch.batch_id,))
        for scan in bundle.scans:
            self.connection.execute(
                """INSERT INTO scans (scan_id, batch_id, page_id, sha256, path, ordinal, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (scan.scan_id, scan.batch_id, scan.page_id, scan.sha256, scan.path, scan.ordinal, scan.created_at),
            )
