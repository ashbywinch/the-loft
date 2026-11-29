"""JournalEvent."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class JournalEvent:
    """One journal line: the stage, the action, and the action's own facts."""

    stage: str = ""
    action: str = ""
    reason: str = ""
    duration_ms: int | None = None
    error: str = ""
    stages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.stage:
            out["stage"] = self.stage
        out["action"] = self.action
        if self.reason:
            out["reason"] = self.reason
        if self.duration_ms is not None:
            out["duration_ms"] = self.duration_ms
        if self.error:
            out["error"] = self.error
        if self.stages:
            out["stages"] = self.stages
        return out
