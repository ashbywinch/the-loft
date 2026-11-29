"""document_payload."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from loft.live.document_row import (
    DocumentPayload,
    DocumentState,
)

if TYPE_CHECKING:
    pass


def document_payload(document: DocumentState, pages: tuple[str, ...]) -> str:
    """The event payload: the document and its page order."""
    return json.dumps(
        DocumentPayload(document, pages).to_dict(),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
