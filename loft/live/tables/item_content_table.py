"""An item's primary-content rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ItemContentTable(Table):
    """An item's primary-content rows."""

    TABLE = "item_content"
    ID_COLUMN = "item_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("item_id", "kind")
    COLUMNS = (
        "item_id",
        "kind",
        "sha256",
        "trust",
    )

    def for_item(self, item_id: str) -> list[sqlite3.Row]:
        """The item's content rows, in the order they were written."""
        return self.connection.execute(
            "SELECT kind, sha256, trust FROM item_content WHERE item_id = ? ORDER BY rowid",
            (item_id,),
        ).fetchall()

    def clear_for_item(self, item_id: str) -> None:
        """Remove the item's content rows before its replacement writes."""
        self.connection.execute("DELETE FROM item_content WHERE item_id = ?", (item_id,))
