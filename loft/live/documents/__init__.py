"""The documents collection — a grouped boundary and its page order.

TECHSPEC/08 §19.4: `store.documents` reads the grouping; the review writes it
through `change.documents`. The registry's boundary is the source; an agreed
document carries the item link and the confirmed text's sha."""

from __future__ import annotations

from loft.live.documents.document_from_payload import document_from_payload
from loft.live.documents.document_payload import document_payload
from loft.live.documents.documents import Documents

__all__ = ["Documents", "document_payload", "document_from_payload"]
