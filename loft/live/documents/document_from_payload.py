"""document_from_payload."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from loft.live.document_row import (
    DocumentBundle,
    DocumentPage,
    DocumentState,
)

if TYPE_CHECKING:
    pass


# lucidlint: ignore record-shape the event payload wire document_from_payload decodes; the class owns the shape
def document_from_payload(payload: dict[str, Any], version: int) -> DocumentBundle:
    """The document and page order an event carries."""
    raw = payload["document"]
    document = DocumentState(
        document_id=str(raw["document_id"]),
        item_id=raw.get("item_id"),
        batch_id=str(raw["batch_id"]),
        doc_index=int(raw["doc_index"]),
        title=raw.get("title"),
        date_json=raw.get("date_json"),
        date=raw.get("date"),
        date2=raw.get("date2"),
        date_precision=raw.get("date_precision"),
        status=str(raw["status"]),
        greeting=raw.get("greeting"),
        signoff=raw.get("signoff"),
        text_sha=raw.get("text_sha"),
        confirmed_at=raw.get("confirmed_at"),
        version=version,
    )
    pages = tuple(
        DocumentPage(document_id=document.document_id, page_id=str(page_id), ordinal=index)
        for index, page_id in enumerate(payload.get("pages") or [])
    )
    return DocumentBundle(document=document, pages=pages)
