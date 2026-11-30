"""DocumentPayload."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from loft.live.document_row.document_bundle import DocumentBundle
from loft.live.document_row.document_page import DocumentPage
from loft.live.document_row.document_state import DocumentState


@dataclass(frozen=True)
class DocumentPayload:
    """The document event's payload: the record and its page order."""

    document: DocumentState
    pages: tuple[str, ...]

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> DocumentPayload:
        """The document and page order an event carries."""
        document = raw["document"]
        return cls(
            DocumentState(
                document_id=str(document["document_id"]),
                item_id=document.get("item_id"),
                batch_id=str(document["batch_id"]),
                doc_index=int(document["doc_index"]),
                title=document.get("title"),
                date_json=document.get("date_json"),
                date=document.get("date"),
                date2=document.get("date2"),
                date_precision=document.get("date_precision"),
                status=str(document["status"]),
                greeting=document.get("greeting"),
                signoff=document.get("signoff"),
                text_sha=document.get("text_sha"),
                confirmed_at=document.get("confirmed_at"),
            ),
            tuple(str(page_id) for page_id in raw.get("pages") or []),
        )

    def bundle(self, version: int) -> DocumentBundle:
        """The projection's bundle: the document at this version, its pages
        as ordinals."""
        document = replace(self.document, version=version)
        return DocumentBundle(
            document=document,
            pages=tuple(
                DocumentPage(document_id=document.document_id, page_id=page_id, ordinal=index)
                for index, page_id in enumerate(self.pages)
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"document": self.document.to_dict(), "pages": list(self.pages)}
