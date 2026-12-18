"""The /api/sync/confirmations answer.

The document the receiver recorded — the batch, the document's index in it,
and the archive item an agreed document became (empty for a rejection) — so
the frontend can mark the pushed item received, drain the outbox, and link
the reviewer to what they just agreed.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ConfirmationAnswer:
    """The confirmation receiver's answer: the recorded document."""

    batch_id: str
    doc_index: int
    item_id: str = ""
    ok: bool = True
