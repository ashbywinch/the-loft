"""DocumentRow."""

from __future__ import annotations

from typing import Any

from loft.live.document_row.document_state import DocumentState
from loft.live.person_row import RowPosition


class DocumentRow:
    """The document row mapping."""

    @classmethod
    def to_values(cls, document: DocumentState, position: RowPosition) -> tuple[Any, ...]:
        return (
            document.document_id,
            document.item_id,
            document.batch_id,
            document.doc_index,
            document.title,
            document.date_json,
            document.date,
            document.date2,
            document.date_precision,
            document.status,
            document.greeting,
            document.signoff,
            document.text_sha,
            document.confirmed_at,
            position.version,
            position.event_no,
            position.event_seq,
            position.updated_at,
        )
