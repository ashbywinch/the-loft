"""The page reading rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ReadingsTable(Table):
    """The page reading rows."""

    TABLE = "readings"
    ID_COLUMN = "page_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "page_id",
        "reading_sha",
        "corrected_sha",
        "rows",
        "words",
        "event_seq",
    )

    def for_page(self, page_id: str) -> sqlite3.Row | None:
        """The page's reading row, or None."""
        return self.select(page_id)

    def clear_for_page(self, page_id: str) -> None:
        """Remove the page's reading before its replacement writes."""
        self.delete(page_id)
