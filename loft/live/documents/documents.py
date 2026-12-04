"""Documents."""

from __future__ import annotations

from dataclasses import replace

from loft.live.document_row import (
    DocumentBundle,
    DocumentPage,
    DocumentProjection,
    DocumentState,
)
from loft.live.documents.document_payload import document_payload
from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.person_row import RowPosition
from loft.live.repository import Repository


class Documents(Repository[DocumentState]):
    """The document collection: read through the store, write through a change."""

    PROJECTION = DocumentProjection
    KIND = "document"

    # -- reads -------------------------------------------------------------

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
        deleted = document.status == "deleted"
        if base is None:
            if current is not None:
                raise Conflict(f"document {document.document_id} exists")
            # the id may still be held by a tombstone; bringing it back
            # supersedes that row
            base = self._stored_version(document.document_id)
            if base is not None:
                event_type = "deleted" if deleted else "superseded"
                version = base + 1
            else:
                event_type = "deleted" if deleted else "created"
                version = 1
        else:
            if current is None:
                raise NotFound(f"no document {document.document_id}")
            if current.version != base:
                raise StaleVersion(current=current, base=base)
            event_type = "deleted" if deleted else "superseded"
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

    def _stored_version(self, document_id: str) -> int | None:
        """The id's row version, tombstone included.

        A tombstone keeps its row (append-only), and a projection rebuild
        replays the `deleted` event, so this version is the same before and
        after a rebuild: a grouping that brings the document back supersedes it
        and the version keeps counting instead of starting again at 1."""
        return self.projection.current_version(document_id)

    def tombstone(self, document_id: str) -> DocumentState:
        """Mark the document deleted — one change, its page links gone with it.

        The row stays (append-only): every read filters the tombstone, and a
        rebuild replays the `deleted` event to the same state."""
        current = self.require(document_id)
        return self.save(replace(current, status="deleted"), (), base=current.version)
