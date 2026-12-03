"""The page's drawn-line correction rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class RowAdjustmentsTable(Table):
    """The page's drawn-line correction rows."""

    TABLE = "row_adjustments"
    ID_COLUMN = "page_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "page_id",
        "sha256",
        "updated_at",
        "event_seq",
    )

    def for_page(self, page_id: str) -> sqlite3.Row | None:
        """The page's correction row, or None."""
        return self.select(page_id)

    def clear_for_page(self, page_id: str) -> None:
        """Remove the page's correction before its replacement writes."""
        self.delete(page_id)
