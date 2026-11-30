"""session_from_payload."""

from __future__ import annotations

from typing import Any

from loft.live.review_row.session_payload import SessionPayload
from tools.records import Session, string_map


# lucidlint: ignore record-shape the event payload wire session_from_payload decodes; the class owns the shape
def session_from_payload(payload: dict[str, Any]) -> SessionPayload:
    """The session and its thinking-sha map an event carries."""
    return SessionPayload(
        Session.from_dict(payload["session"]),
        string_map(payload.get("thinking")),
    )
