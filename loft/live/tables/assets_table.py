"""The asset catalog."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class AssetsTable(Table):
    """The asset catalog."""

    TABLE = "assets"
    ID_COLUMN = "asset_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "asset_id",
        "sha256",
        "kind",
        "mime",
        "size",
        "path",
        "derivative_of",
        "event_seq",
    )

    def all_by_id(self) -> list[sqlite3.Row]:
        """Every asset in id order — the backup's catalogue."""
        return self.connection.execute(f"SELECT {', '.join(self.COLUMNS)} FROM assets ORDER BY asset_id").fetchall()

    def paths(self) -> list[sqlite3.Row]:
        """Every asset's sha and path — the verification's file check."""
        return self.connection.execute("SELECT sha256, path FROM assets").fetchall()
