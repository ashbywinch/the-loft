"""The body the laptop posts to `/internal/outbox/{id}/result`."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CommandResultRequest:
    """One command's terminal outcome and reason for the D1 outbox row."""

    outcome: str
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {"outcome": self.outcome, "reason": self.reason}
