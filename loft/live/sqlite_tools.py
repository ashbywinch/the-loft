"""The in-process SQLite helpers the operational commands share.

`sqlite3` is legal only under `loft/live/` (TECHSPEC/08 §19.2); the archive's
backup/verify commands call these two helpers instead of importing it.
"""

from __future__ import annotations

import sqlite3


def memory_connection() -> sqlite3.Connection:
    """One in-memory connection with row access by column name."""
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    return connection


def complete_statement(sql: str) -> bool:
    """Whether the buffered SQL is one complete statement."""
    return sqlite3.complete_statement(sql)
