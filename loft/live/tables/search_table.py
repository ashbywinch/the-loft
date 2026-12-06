"""The FTS5 index table — `search_docs.doc_id` is the FTS rowid.

The virtual table is not a projection in the `Table` family's sense (its
columns are the indexed text, not a record's fields), so it has its own
gateway and is not listed in `Tables.ALL`. The SQL lives here: the projector
owns the documents, the gateway owns the statements.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import override

from loft.live.tables.table import Table


@dataclass(frozen=True)
class SearchIndexRow:
    """One indexed document's content keyed by its entity — the digest row."""

    entity_kind: str
    entity_id: str
    title: str
    body: str


class SearchTable(Table):
    """The FTS5 index: delete, insert and query by its doc_id rowid."""

    TABLE = "search"
    ID_COLUMN = "rowid"
    VERSION_COLUMN = None
    COLUMNS = ("title", "body")

    @override
    def clear(self) -> None:
        """Drop every indexed document — the rebuild's first step."""
        self.connection.execute("DELETE FROM search")

    def create(self) -> None:
        """Create the virtual table when a restored database has only the
        typed rows (the backup never carries the regenerable index)."""
        self.connection.execute(
            "CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(title, body, tokenize = 'unicode61')"
        )

    def delete_doc(self, doc_id: int) -> None:
        """Remove one document by its rowid — the indexed update path."""
        self.connection.execute("DELETE FROM search WHERE rowid = ?", (doc_id,))

    def insert_doc(self, doc_id: int, title: str, body: str) -> None:
        """Write one document at its identity row's doc_id."""
        self.connection.execute(
            "INSERT INTO search (rowid, title, body) VALUES (?, ?, ?)",
            (doc_id, title, body),
        )

    def query(self, match: str, *, limit: int) -> list[sqlite3.Row]:
        """The indexed hits for an FTS5 MATCH expression, best rank first."""
        return self.connection.execute(
            """SELECT search_docs.entity_kind, search_docs.entity_id, search.title, bm25(search) AS rank
               FROM search JOIN search_docs ON search_docs.doc_id = search.rowid
               WHERE search MATCH ? ORDER BY rank, search_docs.entity_kind, search_docs.entity_id LIMIT ?""",
            (match, limit),
        ).fetchall()

    def documents(self) -> list[sqlite3.Row]:
        """Every indexed document with its entity, in key order."""
        return self.connection.execute(
            """SELECT search_docs.entity_kind, search_docs.entity_id, search.title, search.body
               FROM search JOIN search_docs ON search_docs.doc_id = search.rowid
               ORDER BY search_docs.entity_kind, search_docs.entity_id"""
        ).fetchall()

    def digest_rows(self) -> list[SearchIndexRow]:
        """The index's content keyed by entity (never by the generated doc_id),
        so an incremental update and a full rebuild digest the same."""
        return [
            SearchIndexRow(
                entity_kind=str(row["entity_kind"]),
                entity_id=str(row["entity_id"]),
                title=str(row["title"]),
                body=str(row["body"]),
            )
            for row in self.documents()
        ]
