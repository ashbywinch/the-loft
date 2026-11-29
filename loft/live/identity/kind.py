"""One identity collection's description — the rules its four kinds carry.

A `Kind` names one collection's table, columns, record mapping and — where the
collection owns child rows — the entries that belong to one of its records.
The rules every kind needs are methods here rather than repeated per
collection: the id a record is stored under, and what deleting a record removes.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from loft.live.identity.child_rows import ChildRows
from loft.live.person_row import RowPosition


@dataclass(frozen=True)
class Kind:
    """One identity collection's table, columns, record mapping and child rows."""

    name: str
    table: str
    id_column: str
    columns: tuple[str, ...]
    to_values: Callable[[Any, RowPosition], tuple[Any, ...]]
    from_row: Callable[[sqlite3.Row], Any]
    entity_kind: str
    from_payload: Callable[[dict[str, Any]], Any]
    id_of: Callable[[Any], str] | None = None
    children: ChildRows | None = None

    def record_id_of(self, record: Any) -> str:
        """The id this record is stored under — its own, unless the kind
        computes the id from the record (a relationship's edge id)."""
        return self.id_of(record) if self.id_of is not None else str(record.id)

    def delete(self, connection: sqlite3.Connection, entity_id: str) -> None:
        """Remove one record's projection rows — the row itself, then the child
        rows this kind owns. The event log keeps the history."""
        connection.execute(f"DELETE FROM {self.table} WHERE {self.id_column} = ?", (entity_id,))
        if self.children is not None:
            self.children.clear(connection, entity_id)
