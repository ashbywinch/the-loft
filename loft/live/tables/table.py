"""The table gateway base — one table's SQL, generated from its declared columns.

A gateway is the data-access boundary for one table (Fowler's Table Data
Gateway): it owns the select-by-id, the guarded upsert, the delete and the
version read, plus the named statements for the table's non-routine queries.
The table name, its columns, its key column and its version column are class
constants — the allow-list for every identifier the gateway interpolates — and
every value is bound.

A projection keeps its row mapper and calls its gateway; a collection calls the
gateway for the row it would otherwise spell itself. The schema is the oracle:
`tests/live/test_tables.py` pins each gateway's declared columns against
`PRAGMA table_info`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from typing import Any, ClassVar


class Table:
    """One table's rows: its declared columns and the CRUD generated from them."""

    TABLE: ClassVar[str]
    COLUMNS: ClassVar[tuple[str, ...]]
    ID_COLUMN: ClassVar[str]
    VERSION_COLUMN: ClassVar[str | None] = "version"
    # the upsert's conflict target; the id column alone unless the key is composite
    CONFLICT_COLUMNS: ClassVar[tuple[str, ...] | None] = None
    # database-assigned columns (an AUTOINCREMENT key) — read, never written
    GENERATED: ClassVar[frozenset[str]] = frozenset()

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection: sqlite3.Connection = connection

    def select(self, record_id: str) -> sqlite3.Row | None:
        """The row under the key column, or None."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM {self.TABLE} WHERE {self.ID_COLUMN} = ?",
            (record_id,),
        ).fetchone()

    def all(self) -> list[sqlite3.Row]:
        """Every row in storage order — a named method adds any other order."""
        return self._rows("")

    def all_in_rowid_order(self) -> list[sqlite3.Row]:
        """Every row in storage order — the rebuild digest's defined order."""
        return self._rows(" ORDER BY rowid")

    def ids(self) -> tuple[str, ...]:
        """Every key, in key order."""
        rows = self.connection.execute(
            f"SELECT {self.ID_COLUMN} FROM {self.TABLE} ORDER BY {self.ID_COLUMN}"
        ).fetchall()
        return tuple(str(row[self.ID_COLUMN]) for row in rows)

    def current_version(self, record_id: str) -> int | None:
        """The row's version, or None when the table has no such row."""
        if self.VERSION_COLUMN is None:
            raise ValueError(f"{self.TABLE} has no version column")
        row = self.connection.execute(
            f"SELECT {self.VERSION_COLUMN} FROM {self.TABLE} WHERE {self.ID_COLUMN} = ?",
            (record_id,),
        ).fetchone()
        return None if row is None else int(row[self.VERSION_COLUMN])

    def upsert(self, values: Sequence[Any], *, base: int | None) -> bool:
        """Insert or replace the row only when it still stands at `base`.

        Returns False for a zero-row write — the row moved or is gone; the
        caller raises its own StaleVersion with the record it maps."""
        if self.VERSION_COLUMN is None:
            raise ValueError(f"{self.TABLE} has no version column to guard")
        columns = self.write_columns()
        cursor = self.connection.execute(
            f"INSERT INTO {self.TABLE} ({', '.join(columns)}) VALUES ({self._placeholders(columns)}) "
            f"ON CONFLICT ({', '.join(self.conflict_columns())}) DO UPDATE SET {self._assignments(columns)} "
            f"WHERE {self.TABLE}.{self.VERSION_COLUMN} IS ?",
            (*values, base),
        )
        return cursor.rowcount > 0

    def replace(self, values: Sequence[Any]) -> None:
        """Insert or replace the row — the unversioned tables' whole-row write."""
        columns = self.write_columns()
        self.connection.execute(
            f"INSERT INTO {self.TABLE} ({', '.join(columns)}) VALUES ({self._placeholders(columns)}) "
            f"ON CONFLICT ({', '.join(self.conflict_columns())}) DO UPDATE SET {self._assignments(columns)}",
            tuple(values),
        )

    def insert(self, values: Sequence[Any]) -> sqlite3.Cursor:
        """Insert one row, no conflict handling — a child row's plain append."""
        columns = self.write_columns()
        return self.connection.execute(
            f"INSERT INTO {self.TABLE} ({', '.join(columns)}) VALUES ({self._placeholders(columns)})",
            tuple(values),
        )

    def delete(self, record_id: str) -> None:
        """Remove the row under the key column."""
        self.connection.execute(f"DELETE FROM {self.TABLE} WHERE {self.ID_COLUMN} = ?", (record_id,))

    def clear(self) -> None:
        """Remove every row — the rebuild's drop before its replay."""
        self.connection.execute(f"DELETE FROM {self.TABLE}")

    def _clear(self, column: str, value: Any) -> None:
        """Remove the rows matching one of this table's declared columns.

        The named `clear_for_*` methods call this with a literal column; the
        validation keeps a typo at the gateway boundary, not in SQLite.
        """
        self.connection.execute(f"DELETE FROM {self.TABLE} WHERE {self._column(column)} = ?", (value,))

    def count(self) -> int:
        """The table's row count."""
        return int(self.connection.execute(f"SELECT COUNT(*) FROM {self.TABLE}").fetchone()[0])

    def ordered_ids_by_event(self, entity_kind: str) -> tuple[str, ...]:
        """Every key in its entity's create order — a supersede keeps its place.

        The first event's seq is the create order; a row with no event (a
        rebuilt or legacy row) sorts first by its key, matching the old query.
        """
        rows = self.connection.execute(
            f"""SELECT t.{self.ID_COLUMN} FROM {self.TABLE} t
                LEFT JOIN (SELECT entity_id, MIN(seq) AS first_seq FROM events
                           WHERE entity_kind = ? GROUP BY entity_id) e
                  ON e.entity_id = t.{self.ID_COLUMN}
                ORDER BY COALESCE(e.first_seq, 0), t.{self.ID_COLUMN}""",
            (entity_kind,),
        ).fetchall()
        return tuple(str(row[self.ID_COLUMN]) for row in rows)

    def all_ordered_by_event(self, entity_kind: str) -> list[sqlite3.Row]:
        """Every row in its entity's create order — the collection's one query."""
        columns = ", ".join(f"t.{column}" for column in self.COLUMNS)
        return self.connection.execute(
            f"""SELECT {columns} FROM {self.TABLE} t
                LEFT JOIN (SELECT entity_id, MIN(seq) AS first_seq FROM events
                           WHERE entity_kind = ? GROUP BY entity_id) e
                  ON e.entity_id = t.{self.ID_COLUMN}
                ORDER BY COALESCE(e.first_seq, 0), t.{self.ID_COLUMN}""",
            (entity_kind,),
        ).fetchall()

    @classmethod
    def conflict_columns(cls) -> tuple[str, ...]:
        """The upsert's conflict target — the id column unless the key is composite."""
        return (cls.ID_COLUMN,) if cls.CONFLICT_COLUMNS is None else cls.CONFLICT_COLUMNS

    @classmethod
    def write_columns(cls) -> tuple[str, ...]:
        """The columns a write supplies — every declared column but a generated one."""
        return tuple(column for column in cls.COLUMNS if column not in cls.GENERATED)

    def _rows(self, suffix: str) -> list[sqlite3.Row]:
        return self.connection.execute(f"SELECT {', '.join(self.COLUMNS)} FROM {self.TABLE}{suffix}").fetchall()

    def _assignments(self, columns: Sequence[str]) -> str:
        return ", ".join(f"{column} = excluded.{column}" for column in columns if column not in self.conflict_columns())

    @classmethod
    def _column(cls, name: str) -> str:
        if name not in cls.COLUMNS:
            raise ValueError(f"{cls.TABLE} has no declared column {name!r}")
        return name

    @staticmethod
    def _placeholders(columns: Sequence[str]) -> str:
        return ", ".join("?" for _ in columns)
