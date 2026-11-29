"""SessionWire."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SessionWire:
    """The session event's wire: the session without its thinking, plus the shas."""

    session: dict[str, Any]
    thinking: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {"session": self.session, "thinking": self.thinking}
