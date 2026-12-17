"""The outbox's applied-through cursor — the laptop's progress marker."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from loft.live.tables import SyncStateTable


class SyncCursor:
    """Read and advance a `sync_state` cursor monotonically."""

    NAME = "applied_through"

    def __init__(self, connection: sqlite3.Connection, name: str = NAME) -> None:
        self.connection: sqlite3.Connection = connection
        self.name: str = name
        self.table: SyncStateTable = SyncStateTable(connection)

    def read(self) -> int:
        row = self.table.select(self.name)
        if row is None or row["seq"] is None:
            return 0
        return int(row["seq"])

    def advance(self, seq: int) -> int:
        """Advance to ``seq``; an out-of-order smaller cursor leaves it unchanged."""
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            raise ValueError(f"{self.name} must be a non-negative integer: {seq!r}")
        current = self.read()
        if seq <= current:
            return current
        at = datetime.now(UTC).isoformat()
        self.table.replace((self.name, seq, at, None))
        return seq
