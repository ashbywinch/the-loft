"""SessionPayload."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from loft.live.review_row.session_wire import SessionWire
from loft.records.records import Session, string_map


@dataclass(frozen=True)
class SessionPayload:
    """A review session and its thinking-sha map, as its event carries them."""

    session: Session
    thinking: dict[str, str]

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> SessionPayload:
        """The session and its thinking-sha map an event carries."""
        return cls(Session.from_dict(raw["session"]), string_map(raw.get("thinking")))

    def to_json(self) -> str:
        """The event payload: the session without its thinking text, plus the shas."""
        data = self.session.to_dict()
        for attempt in data["attempts"]:
            for message in attempt["messages"]:
                message.pop("thinking", None)
        return json.dumps(
            SessionWire(data, self.thinking).to_dict(),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        )
