"""The row-link rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class PageRowLinksTable(Table):
    """The row-link rows."""

    TABLE = "page_row_links"
    ID_COLUMN = "link_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "link_id",
        "page_id",
        "insertion_row",
        "target_row",
        "char_offset",
        "state",
        "event_seq",
    )

    def for_page(self, page_id: str) -> list[sqlite3.Row]:
        """The page's insertion links, by insertion row."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM page_row_links WHERE page_id = ? ORDER BY insertion_row",
            (page_id,),
        ).fetchall()

    def clear_for_page(self, page_id: str) -> None:
        """Remove the page's links before its replacement writes."""
        self._clear("page_id", page_id)
