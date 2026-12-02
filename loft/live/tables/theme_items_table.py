"""A theme's curated item edges."""

from __future__ import annotations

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

    def clear_for(self, theme_id: str) -> None:
        """Remove the theme's edges before its replacement writes."""
        self.connection.execute("DELETE FROM theme_items WHERE theme_id = ?", (theme_id,))

    def append(self, theme_id: str, item_id: str, ordinal: int) -> None:
        """Write one ordinal edge."""
        self.insert((theme_id, item_id, ordinal))
