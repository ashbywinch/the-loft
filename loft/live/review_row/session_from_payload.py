"""session_from_payload."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from loft.live.review_row.session_payload import SessionPayload
from tools.records import Session, string_map


def session_from_payload(payload: Mapping[str, Any]) -> SessionPayload:
    """The session and its thinking-sha map an event carries."""
    return SessionPayload(
        Session.from_dict(payload["session"]),
        string_map(payload.get("thinking")),
    )
