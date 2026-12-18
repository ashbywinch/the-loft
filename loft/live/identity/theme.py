"""The themes collection: one theme's row mapping, and its curated item edges.

A theme's `items` are its own record's entries, but the store also keeps them
as the `theme_items` child table (one ordinal edge per entry) so the links are
queryable. The edges are therefore written with the theme and removed with it —
the theme's `Kind` says so, so no reader has to know the child table exists.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from typing import Any

from loft.live.identity.child_rows import ChildRows
from loft.live.identity.json_column import json_column
from loft.live.identity.kind import Kind
from loft.live.person_row import RowPosition
from loft.live.tables import ThemeItemsTable, ThemesTable
from loft.records.theme import Theme


def _values(theme: Theme, position: RowPosition) -> tuple[Any, ...]:
    raw = theme.to_dict()
    return (
        theme.id,
        theme.title,
        str(raw.get("subtitle", "")),
        1 if raw.get("seeded") else 0,
        theme.status,
        json_column(raw.get("basis")),
        json_column(raw),
        position.version,
        position.event_no,
        position.event_seq,
        position.updated_at,
    )


def _row(row: sqlite3.Row) -> Theme:
    record = Theme.from_dict(json.loads(row["body_json"]))
    return replace(record, status=str(row["status"]), version=row["version"])


def _write_items(connection: sqlite3.Connection, theme: Theme) -> None:
    """The theme's curated entries as the child table's ordinal edges."""
    table = ThemeItemsTable(connection)
    _clear_items(connection, theme.id)
    seen: set[str] = set()
    for ordinal, entry in enumerate(theme.raw.get("items") or []):
        item_id = str(entry.get("id", ""))
        if not item_id or item_id in seen:
            continue
        seen.add(item_id)
        table.append(theme.id, item_id, ordinal)


def _clear_items(connection: sqlite3.Connection, entity_id: str) -> None:
    ThemeItemsTable(connection).clear_for(entity_id)


THEME = Kind(
    name="themes",
    gateway=ThemesTable,
    to_values=_values,
    from_row=_row,
    entity_kind="theme",
    from_payload=Theme.from_dict,
    children=ChildRows(write=_write_items, clear=_clear_items),
)
