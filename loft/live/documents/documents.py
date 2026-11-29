"""Documents."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING

from loft.live.document_row import (
    DocumentBundle,
    DocumentPage,
    DocumentProjection,
    DocumentState,
)
from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.person_row import RowPosition

if TYPE_CHECKING:
    from loft.live.change import Change

from loft.live.documents.document_payload import document_payload


class Documents:
    """The document collection: read through the store, write through a change."""

    def __init__(self, connection: sqlite3.Connection, change: Change | None = None) -> None:
        self.projection: DocumentProjection = DocumentProjection(connection)
        self.change: Change | None = change

    # -- reads -------------------------------------------------------------

    def get(self, document_id: str) -> DocumentState | None:
        return self.projection.get(document_id)

    def require(self, document_id: str) -> DocumentState:
        document = self.get(document_id)
        if document is None:
            raise NotFound(f"no document {document_id}")
        return document

    def pages(self, document_id: str) -> tuple[DocumentPage, ...]:
        return self.projection.pages(document_id)

    def for_batch(self, batch_id: str) -> tuple[DocumentState, ...]:
        return self.projection.for_batch(batch_id)

    def all(self) -> tuple[DocumentState, ...]:
        return self.projection.all()

    # -- writes ------------------------------------------------------------

    def save(
        self,
        document: DocumentState,
        pages: tuple[str, ...],
        *,
        base: int | None = None,
        text: str | None = None,
    ) -> DocumentState:
        """Write a create (base None) or a supersede; the pages are the order."""
        change = self.change
        if change is None:
            raise Conflict("documents.save needs a change")
        current = self.get(document.document_id)
        if base is None:
            if current is not None:
                raise Conflict(f"document {document.document_id} exists")
            event_type = "created"
            version = 1
        else:
            if current is None:
                raise NotFound(f"no document {document.document_id}")
            if current.version != base:
                raise StaleVersion(current=current, base=base)
            event_type = "superseded"
            version = base + 1
        if document.status == "confirmed" and not document.item_id:
            raise Conflict(f"document {document.document_id} is confirmed without an item")
        text_sha = document.text_sha
        if text is not None:
            text_sha = change.content.put(text.encode("utf-8"), mime="text/plain")
        saved = replace(document, text_sha=text_sha, version=version)
        payload = document_payload(saved, pages)
        event = change.append(
            entity_kind="document",
            entity_id=document.document_id,
            event_type=event_type,
            entity_version=version,
            payload=payload,
        )
        rows = tuple(
            DocumentPage(document_id=document.document_id, page_id=page_id, ordinal=index)
            for index, page_id in enumerate(pages)
        )
        self.projection.write(
            DocumentBundle(document=saved, pages=rows),
            RowPosition(
                version=version,
                event_no=event["event_no"],
                event_seq=event["seq"],
                updated_at=event["recorded_at"],
            ),
            base=base,
        )
        return saved
