"""AdjustmentState."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AdjustmentState:
    """The reviewer's drawn row lines for a page (the second blob)."""

    page_id: str
    sha256: str
    updated_at: str
    event_seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {"sha256": self.sha256, "updated_at": self.updated_at}
