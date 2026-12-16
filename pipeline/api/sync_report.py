"""The outcome of one outbox drain pass."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SyncReport:
    """How many commands a drain applied, parked or rejected."""

    applied: int = 0
    parked: int = 0
    rejected: int = 0

    @property
    def total(self) -> int:
        return self.applied + self.parked + self.rejected

    def to_dict(self) -> dict[str, Any]:
        # lucidlint: ignore record-shape the sync report wire
        return {"applied": self.applied, "parked": self.parked, "rejected": self.rejected, "total": self.total}
