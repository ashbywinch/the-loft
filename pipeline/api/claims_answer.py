"""ClaimsAnswer — the review queue route's wire record."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ClaimsAnswer:
    """The open review queue: its counts by origin, and the claims themselves."""

    counts: dict[str, int]
    open: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {"counts": self.counts, "open": self.open}
