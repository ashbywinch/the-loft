"""The document projection — a registry boundary and the pages it runs over.

TECHSPEC/05 §18.4: `documents` is the grouped writing's state and
`document_pages` the page order. The registry's boundary is the source; the
item link and the confirmed text are carried where the boundary has them."""

from __future__ import annotations

from loft.live.document_row.document_bundle import DocumentBundle
from loft.live.document_row.document_evidence import DocumentEvidence, evidence_of
from loft.live.document_row.document_page import DocumentPage
from loft.live.document_row.document_payload import DocumentPayload
from loft.live.document_row.document_projection import DocumentProjection
from loft.live.document_row.document_row import DocumentRow
from loft.live.document_row.document_state import DocumentState

__all__ = [
    "DocumentBundle",
    "DocumentEvidence",
    "DocumentPage",
    "DocumentPayload",
    "DocumentProjection",
    "DocumentRow",
    "DocumentState",
    "evidence_of",
]
