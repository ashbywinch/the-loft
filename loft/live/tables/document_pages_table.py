"""A document's page edges."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class DocumentPagesTable(Table):
    """A document's page edges."""

    TABLE = "document_pages"
    ID_COLUMN = "document_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("document_id", "page_id")
    COLUMNS = (
        "document_id",
        "page_id",
        "ordinal",
    )

    def for_document(self, document_id: str) -> list[sqlite3.Row]:
        """The document's pages in ordinal order."""
        return self.connection.execute(
            "SELECT document_id, page_id, ordinal FROM document_pages WHERE document_id = ? ORDER BY ordinal",
            (document_id,),
        ).fetchall()

    def clear_for_document(self, document_id: str) -> None:
        """Remove the document's pages before its replacement writes."""
        self.connection.execute("DELETE FROM document_pages WHERE document_id = ?", (document_id,))
