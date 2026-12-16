"""The `command/rejected` event payload — a parked or refused command's outcome."""

from __future__ import annotations

import json
from dataclasses import dataclass


@dataclass(frozen=True)
class CommandRejectionPayload:
    """The terminal parked/rejected outcome and its reason."""

    outcome: str
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {"outcome": self.outcome, "reason": self.reason}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True)
