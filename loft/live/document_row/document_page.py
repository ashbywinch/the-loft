"""DocumentPage."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DocumentPage:
    """One page in a document's reading order."""

    document_id: str
    page_id: str
    ordinal: int
