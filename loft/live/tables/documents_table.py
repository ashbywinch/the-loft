"""The document rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class DocumentsTable(Table):
    """The document rows."""

    TABLE = "documents"
    ID_COLUMN = "document_id"
    COLUMNS = (
        "document_id",
        "item_id",
        "batch_id",
        "doc_index",
        "title",
        "date_json",
        "date",
        "date2",
        "date_precision",
        "status",
        "greeting",
        "signoff",
        "text_sha",
        "confirmed_at",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )

    def for_batch(self, batch_id: str) -> list[sqlite3.Row]:
        """The batch's documents in document order."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM documents WHERE batch_id = ? ORDER BY doc_index",
            (batch_id,),
        ).fetchall()

    def for_item(self, item_id: str) -> list[sqlite3.Row]:
        """The documents confirmed into one item, in id order."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM documents WHERE item_id = ? ORDER BY document_id",
            (item_id,),
        ).fetchall()

    def confirmed(self) -> list[sqlite3.Row]:
        """Every confirmed document's id and item — the authority gate's read."""
        return self.connection.execute(
            "SELECT document_id, item_id FROM documents WHERE status = 'confirmed' ORDER BY document_id"
        ).fetchall()

    def batch_ids(self) -> tuple[str, ...]:
        """Every batch that has documents, in batch order."""
        rows = self.connection.execute("SELECT DISTINCT batch_id FROM documents ORDER BY batch_id").fetchall()
        return tuple(str(row["batch_id"]) for row in rows)
