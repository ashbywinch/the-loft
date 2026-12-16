"""The local mirror route's acknowledgement: the session and ordinal it wrote."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MirrorMessageAnswer:
    """One mirrored message's session and ordinal."""

    session_id: str
    ordinal: int
    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "session_id": self.session_id, "ordinal": self.ordinal}
