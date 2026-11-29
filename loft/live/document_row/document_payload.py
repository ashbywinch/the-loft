"""DocumentPayload."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.live.document_row.document_state import DocumentState


@dataclass(frozen=True)
class DocumentPayload:
    """The document event's payload: the record and its page order."""

    document: DocumentState
    pages: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"document": self.document.to_dict(), "pages": list(self.pages)}
