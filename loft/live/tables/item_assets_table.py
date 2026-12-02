"""An item's asset edges, paired with the catalog path."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ItemAssetsTable(Table):
    """An item's asset edges, paired with the catalog path."""

    TABLE = "item_assets"
    ID_COLUMN = "item_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("item_id", "asset_id")
    COLUMNS = (
        "item_id",
        "asset_id",
        "kind",
        "caption",
        "ordinal",
    )

    def for_item(self, item_id: str) -> list[sqlite3.Row]:
        """The item's asset edges in ordinal order, each with its catalog path."""
        return self.connection.execute(
            """SELECT edge.asset_id, edge.kind, edge.caption, edge.ordinal, asset.path
               FROM item_assets edge LEFT JOIN assets asset ON asset.asset_id = edge.asset_id
               WHERE edge.item_id = ? ORDER BY edge.ordinal""",
            (item_id,),
        ).fetchall()

    def clear_for_item(self, item_id: str) -> None:
        """Remove the item's asset edges before its replacement writes."""
        self.connection.execute("DELETE FROM item_assets WHERE item_id = ?", (item_id,))
