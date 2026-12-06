"""An item's reference edges."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ItemRefsTable(Table):
    """An item's reference edges."""

    TABLE = "item_refs"
    ID_COLUMN = "item_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("item_id", "ref_kind", "ref_id")
    COLUMNS = (
        "item_id",
        "ref_kind",
        "ref_id",
        "status",
        "date_json",
        "date",
        "date2",
        "date_precision",
        "basis_json",
        "event_seq",
    )

    def for_item(self, item_id: str) -> list[sqlite3.Row]:
        """The item's references, in the order they were written."""
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM item_refs
                WHERE item_id = ? ORDER BY rowid""",
            (item_id,),
        ).fetchall()

    def for_ref(self, ref_kind: str, ref_id: str) -> tuple[str, ...]:
        """The item ids that link this record — the search reindex's dirty set."""
        rows = self.connection.execute(
            "SELECT item_id FROM item_refs WHERE ref_kind = ? AND ref_id = ? ORDER BY item_id",
            (ref_kind, ref_id),
        ).fetchall()
        return tuple(str(row["item_id"]) for row in rows)

    def clear_for_item(self, item_id: str) -> None:
        """Remove the item's references before its replacement writes."""
        self._clear("item_id", item_id)
