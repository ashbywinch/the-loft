"""A theme's curated item edges."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ThemeItemsTable(Table):
    """A theme's curated item edges."""

    TABLE = "theme_items"
    ID_COLUMN = "theme_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("theme_id", "item_id")
    COLUMNS = (
        "theme_id",
        "item_id",
        "ordinal",
    )

    def for_item(self, item_id: str) -> list[sqlite3.Row]:
        """The item's curated edges, in ordinal order."""
        return self.connection.execute(
            "SELECT theme_id, item_id, ordinal FROM theme_items WHERE item_id = ? ORDER BY theme_id",
            (item_id,),
        ).fetchall()

    def clear_for(self, theme_id: str) -> None:
        """Remove the theme's edges before its replacement writes."""
        self._clear("theme_id", theme_id)

    def append(self, theme_id: str, item_id: str, ordinal: int) -> None:
        """Write one ordinal edge."""
        self.insert((theme_id, item_id, ordinal))
