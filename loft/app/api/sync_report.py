"""The outcome of one outbox drain pass."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SyncReport:
    """How many commands a drain applied, parked or rejected."""

    applied: int = 0
    parked: int = 0
    rejected: int = 0

    @property
    def total(self) -> int:
        return self.applied + self.parked + self.rejected
