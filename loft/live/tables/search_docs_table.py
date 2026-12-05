"""The search-document identity rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class SearchDocsTable(Table):
    """The search-document identity rows: doc_id ← (entity_kind, entity_id)."""

    TABLE = "search_docs"
    ID_COLUMN = "doc_id"
    VERSION_COLUMN = None
    GENERATED = frozenset({"doc_id"})
    COLUMNS = (
        "doc_id",
        "entity_kind",
        "entity_id",
    )

    def doc_id(self, entity_kind: str, entity_id: str) -> int | None:
        """The FTS rowid for the entity, or None when it is not indexed."""
        row = self.connection.execute(
            "SELECT doc_id FROM search_docs WHERE entity_kind = ? AND entity_id = ?",
            (entity_kind, entity_id),
        ).fetchone()
        return None if row is None else int(row["doc_id"])

    def add(self, entity_kind: str, entity_id: str) -> int:
        """Insert the identity row and return its generated doc_id."""
        cursor = self.connection.execute(
            "INSERT INTO search_docs (entity_kind, entity_id) VALUES (?, ?)",
            (entity_kind, entity_id),
        )
        assert cursor.lastrowid is not None, "an INSERT always has a rowid"
        return int(cursor.lastrowid)

    def remove(self, entity_kind: str, entity_id: str) -> int | None:
        """Delete the entity's identity row and return the doc_id it held."""
        doc_id = self.doc_id(entity_kind, entity_id)
        if doc_id is None:
            return None
        self.connection.execute("DELETE FROM search_docs WHERE doc_id = ?", (doc_id,))
        return doc_id

    def entities(self) -> list[sqlite3.Row]:
        """Every identity row in key order — the digest's stable order."""
        return self.connection.execute(
            "SELECT entity_kind, entity_id FROM search_docs ORDER BY entity_kind, entity_id"
        ).fetchall()
