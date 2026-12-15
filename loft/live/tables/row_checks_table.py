"""The per-row review checks."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class RowChecksTable(Table):
    """The per-row review checks."""

    TABLE = "row_checks"
    ID_COLUMN = "page_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("page_id", "ordinal", "reviewer_person_id")
    COLUMNS = (
        "page_id",
        "ordinal",
        "reviewer_person_id",
        "state",
        "at",
        "event_seq",
    )

    def for_page(self, page_id: str) -> list[sqlite3.Row]:
        """The page's ticks, by reviewer and row."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM row_checks WHERE page_id = ? ORDER BY ordinal, reviewer_person_id",
            (page_id,),
        ).fetchall()

    def clear_for_page(self, page_id: str) -> None:
        """Remove the page's ticks before its replacement writes."""
        self._clear("page_id", page_id)
