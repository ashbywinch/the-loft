"""A batch's scan rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ScansTable(Table):
    """A batch's scan rows."""

    TABLE = "scans"
    ID_COLUMN = "scan_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "scan_id",
        "batch_id",
        "page_id",
        "sha256",
        "path",
        "ordinal",
        "created_at",
    )

    def for_batch(self, batch_id: str) -> list[sqlite3.Row]:
        """The batch's scans in ordinal order."""
        return self.connection.execute(
            """SELECT scan_id, batch_id, page_id, sha256, path, ordinal, created_at
               FROM scans WHERE batch_id = ? ORDER BY ordinal""",
            (batch_id,),
        ).fetchall()

    def clear_for_batch(self, batch_id: str) -> None:
        """Remove the batch's scans before its replacement writes."""
        self.connection.execute("DELETE FROM scans WHERE batch_id = ?", (batch_id,))
