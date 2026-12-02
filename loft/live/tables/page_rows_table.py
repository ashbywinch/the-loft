"""A page's transcription rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class PageRowsTable(Table):
    """A page's transcription rows."""

    TABLE = "page_rows"
    ID_COLUMN = "page_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("page_id", "ordinal")
    COLUMNS = (
        "page_id",
        "ordinal",
        "source",
        "trust",
        "text",
        "box",
        "kind",
        "orientation",
        "revision",
        "event_seq",
    )

    def for_page(self, page_id: str) -> list[sqlite3.Row]:
        """The page's rows in ordinal order."""
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM page_rows
                WHERE page_id = ? ORDER BY ordinal""",
            (page_id,),
        ).fetchall()

    def clear_for_page(self, page_id: str) -> None:
        """Remove the page's rows before its replacement writes."""
        self.connection.execute("DELETE FROM page_rows WHERE page_id = ?", (page_id,))
