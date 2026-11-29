"""DocumentBundle."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.document_row.document_page import DocumentPage
from loft.live.document_row.document_state import DocumentState


@dataclass(frozen=True)
class DocumentBundle:
    """The document row and its pages."""

    document: DocumentState
    pages: tuple[DocumentPage, ...]
