"""What the write seam decided about one remote command."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True)
class CommandOutcome:
    """One command's terminal outcome and, when non-applied, its reason."""

    OUTCOMES: ClassVar[tuple[str, ...]] = ("applied", "parked", "rejected")

    command_id: str
    outcome: str = "applied"
    reason: str = ""

    def __post_init__(self) -> None:
        if self.outcome not in self.OUTCOMES:
            raise ValueError(f"unknown command outcome: {self.outcome!r}")

    @classmethod
    def applied(cls, command_id: str) -> CommandOutcome:
        return cls(command_id=command_id, outcome="applied")

    @classmethod
    def parked(cls, command_id: str, reason: str) -> CommandOutcome:
        return cls(command_id=command_id, outcome="parked", reason=reason)

    @classmethod
    def rejected(cls, command_id: str, reason: str) -> CommandOutcome:
        return cls(command_id=command_id, outcome="rejected", reason=reason)

    def to_dict(self) -> dict[str, str]:
        return {"command_id": self.command_id, "outcome": self.outcome, "reason": self.reason}
