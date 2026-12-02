"""The content store: bytes keyed by sha256."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ContentTable(Table):
    """The content store: bytes keyed by sha256."""

    TABLE = "content"
    ID_COLUMN = "sha256"
    VERSION_COLUMN = None
    COLUMNS = (
        "sha256",
        "mime",
        "size",
        "bytes",
        "path",
        "created_at",
    )

    def has(self, sha256: str) -> bool:
        """Whether the sha is stored."""
        return self.select(sha256) is not None

    def all_by_sha(self) -> list[sqlite3.Row]:
        """Every blob in sha order — the backup's catalogue and content leg."""
        return self.connection.execute(f"SELECT {', '.join(self.COLUMNS)} FROM content ORDER BY sha256").fetchall()

    def with_bytes(self) -> list[sqlite3.Row]:
        """Every blob's sha and bytes — the verification's byte check."""
        return self.connection.execute("SELECT sha256, bytes FROM content").fetchall()
