"""The projection base — one table's rows and the version read they share.

A projection is the row-mapping half of a repository: it knows the table, the
id column and the version column, and it maps the rows to records. Every
versioned projection reads its current version with the same query, so that
query lives here once; the subclasses name their table and columns and add
their own row mappers and writes.
"""

from __future__ import annotations

import sqlite3
from typing import ClassVar


class Projection[RecordT]:
    """One table's rows: its connection, name, id column and version column."""

    TABLE: ClassVar[str]
    ID_COLUMN: ClassVar[str]
    VERSION_COLUMN: ClassVar[str] = "version"

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection: sqlite3.Connection = connection

    def current_version(self, record_id: str) -> int | None:
        """The row's version, or None when the row does not exist."""
        row = self.connection.execute(
            f"SELECT {self.VERSION_COLUMN} FROM {self.TABLE} WHERE {self.ID_COLUMN} = ?",
            (record_id,),
        ).fetchone()
        return None if row is None else int(row[self.VERSION_COLUMN])
