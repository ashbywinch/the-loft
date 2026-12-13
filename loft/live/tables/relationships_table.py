"""The relationship edge rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class RelationshipsTable(Table):
    """The relationship edge rows."""

    TABLE = "relationships"
    ID_COLUMN = "relationship_id"
    COLUMNS = (
        "relationship_id",
        "a_kind",
        "a_id",
        "b_kind",
        "b_id",
        "kind",
        "label_a",
        "label_b",
        "date_json",
        "basis_json",
        "status",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )

    def for_endpoint(self, entity_kind: str, entity_id: str) -> list[sqlite3.Row]:
        """The edges naming one endpoint, in id order."""
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM relationships
                WHERE (a_kind = ? AND a_id = ?) OR (b_kind = ? AND b_id = ?)
                ORDER BY relationship_id""",
            (entity_kind, entity_id, entity_kind, entity_id),
        ).fetchall()
