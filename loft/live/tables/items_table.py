"""The item rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ItemsTable(Table):
    """The item rows."""

    TABLE = "items"
    ID_COLUMN = "item_id"
    COLUMNS = (
        "item_id",
        "type",
        "title",
        "date_json",
        "date",
        "date2",
        "date_precision",
        "status",
        "source",
        "description",
        "provenance",
        "sensitive",
        "created",
        "identified",
        "date_mentions_json",
        "extra_json",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )

    def versions(self) -> list[sqlite3.Row]:
        """Every item's id and stored version — the migration's version check."""
        return self.connection.execute("SELECT item_id, version FROM items").fetchall()

    def unmapped(self) -> list[sqlite3.Row]:
        """Every item's id and its unmapped fields — where the links outside
        `item_refs` live: the comment anchor and the kept extraction matches."""
        return self.connection.execute("SELECT item_id, extra_json FROM items ORDER BY item_id").fetchall()

    def non_deleted_ids(self, limit: int) -> list[sqlite3.Row]:
        """A sample of live item ids, in id order."""
        return self.connection.execute(
            "SELECT item_id FROM items WHERE status <> 'deleted' ORDER BY item_id LIMIT ?",
            (limit,),
        ).fetchall()
