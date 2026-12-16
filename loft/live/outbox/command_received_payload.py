"""The `command/received` event payload — the work item the outbox handed over."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CommandReceivedPayload:
    """The immutable command carried into the log by a `received` event."""

    kind: str
    target_id: str
    base_version: int | None
    payload: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "target_id": self.target_id,
            "base_version": self.base_version,
            "payload": self.payload,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
