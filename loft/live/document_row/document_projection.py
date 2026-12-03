"""DocumentProjection."""

from __future__ import annotations

import sqlite3

from loft.live.document_row.document_bundle import DocumentBundle
from loft.live.document_row.document_page import DocumentPage
from loft.live.document_row.document_row import DocumentRow
from loft.live.document_row.document_state import DocumentState
from loft.live.errors import StaleVersion
from loft.live.person_row import RowPosition
from loft.live.projection import Projection
from loft.live.tables import DocumentPagesTable, DocumentsTable


class DocumentProjection(Projection[DocumentState, DocumentsTable]):
    """One connection's document rows: the reader and the guarded writer."""

    TABLE_CLASS = DocumentsTable
    pages_table: DocumentPagesTable

    def __init__(self, connection: sqlite3.Connection) -> None:
        super().__init__(connection)
        self.pages_table = DocumentPagesTable(connection)

    def get(self, document_id: str) -> DocumentState | None:
        row = self.table.select(document_id)
        if row is None or row["status"] == "deleted":
            return None
        return self._document(row)

    def pages(self, document_id: str) -> tuple[DocumentPage, ...]:
        """The document's page links, in reading order; a tombstone has none."""
        row = self.table.select(document_id)
        if row is None or row["status"] == "deleted":
            return ()
        rows = self.pages_table.for_document(document_id)
        return tuple(
            DocumentPage(document_id=row["document_id"], page_id=row["page_id"], ordinal=row["ordinal"]) for row in rows
        )

    def for_batch(self, batch_id: str) -> tuple[DocumentState, ...]:
        """The batch's live documents, in document order; a tombstone is not a document."""
        return tuple(self._document(row) for row in self.table.for_batch(batch_id) if row["status"] != "deleted")

    def all(self) -> tuple[DocumentState, ...]:
        return tuple(document for batch_id in self.table.batch_ids() for document in self.for_batch(batch_id))

    def write(self, bundle: DocumentBundle, position: RowPosition, *, base: int | None) -> None:
        values = DocumentRow.to_values(bundle.document, position)
        if not self.table.upsert(values, base=base):
            raise StaleVersion(current=self.get(bundle.document.document_id), base=base)
        self.pages_table.clear_for_document(bundle.document.document_id)
        for page in bundle.pages:
            self.pages_table.insert((page.document_id, page.page_id, page.ordinal))

    @staticmethod
    def _document(row: sqlite3.Row) -> DocumentState:
        return DocumentState(
            document_id=row["document_id"],
            item_id=row["item_id"],
            batch_id=row["batch_id"],
            doc_index=row["doc_index"],
            title=row["title"],
            date_json=row["date_json"],
            date=row["date"],
            date2=row["date2"],
            date_precision=row["date_precision"],
            status=row["status"],
            greeting=row["greeting"],
            signoff=row["signoff"],
            text_sha=row["text_sha"],
            confirmed_at=row["confirmed_at"],
            version=row["version"],
        )
