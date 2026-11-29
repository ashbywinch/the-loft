"""DocumentProjection."""

from __future__ import annotations

import sqlite3

from loft.live.document_row.document_bundle import DocumentBundle
from loft.live.document_row.document_page import DocumentPage
from loft.live.document_row.document_row import DocumentRow
from loft.live.document_row.document_state import DocumentState
from loft.live.errors import StaleVersion
from loft.live.person_row import RowPosition


class DocumentProjection:
    """One connection's document rows: the reader and the guarded writer."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection: sqlite3.Connection = connection

    def current_version(self, document_id: str) -> int | None:
        row = self.connection.execute("SELECT version FROM documents WHERE document_id = ?", (document_id,)).fetchone()
        return None if row is None else int(row["version"])

    def get(self, document_id: str) -> DocumentState | None:
        row = self.connection.execute("SELECT * FROM documents WHERE document_id = ?", (document_id,)).fetchone()
        if row is None:
            return None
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

    def pages(self, document_id: str) -> tuple[DocumentPage, ...]:
        rows = self.connection.execute(
            "SELECT document_id, page_id, ordinal FROM document_pages WHERE document_id = ? ORDER BY ordinal",
            (document_id,),
        ).fetchall()
        return tuple(
            DocumentPage(document_id=row["document_id"], page_id=row["page_id"], ordinal=row["ordinal"]) for row in rows
        )

    def for_batch(self, batch_id: str) -> tuple[DocumentState, ...]:
        rows = self.connection.execute(
            "SELECT * FROM documents WHERE batch_id = ? ORDER BY doc_index", (batch_id,)
        ).fetchall()
        return tuple(
            DocumentState(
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
            for row in rows
        )

    def all(self) -> tuple[DocumentState, ...]:
        batch_ids = [
            row["batch_id"]
            for row in self.connection.execute("SELECT DISTINCT batch_id FROM documents ORDER BY batch_id")
        ]
        return tuple(document for batch_id in batch_ids for document in self.for_batch(batch_id))

    def write(self, bundle: DocumentBundle, position: RowPosition, *, base: int | None) -> None:
        values = DocumentRow.to_values(bundle.document, position)
        placeholders = ", ".join("?" for _ in values)
        assignments = ", ".join(
            f"{column} = excluded.{column}" for column in DocumentRow.COLUMNS if column != "document_id"
        )
        cursor = self.connection.execute(
            f"""INSERT INTO documents ({", ".join(DocumentRow.COLUMNS)}) VALUES ({placeholders})
                ON CONFLICT (document_id) DO UPDATE SET {assignments}
                WHERE documents.version IS ?""",
            (*values, base),
        )
        if cursor.rowcount == 0:
            raise StaleVersion(current=self.get(bundle.document.document_id), base=base)
        self.connection.execute("DELETE FROM document_pages WHERE document_id = ?", (bundle.document.document_id,))
        for page in bundle.pages:
            self.connection.execute(
                "INSERT INTO document_pages (document_id, page_id, ordinal) VALUES (?, ?, ?)",
                (page.document_id, page.page_id, page.ordinal),
            )
