"""BatchState."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class BatchState:
    """One adopted batch's current state."""

    batch_id: str
    label: str
    source: str
    path: str
    status: str
    arrived_at: str
    started_at: str
    started_pid: int
    started_host: str
    fingerprint: list[str]
    content_changed: bool
    version: int = 0

    def to_dict(self) -> dict[str, Any]:
        """The batch as the event payload's wire record — the registry fields,
        without the row's version (the event carries the version itself)."""
        return {
            "batch_id": self.batch_id,
            "label": self.label,
            "source": self.source,
            "path": self.path,
            "status": self.status,
            "arrived_at": self.arrived_at,
            "started_at": self.started_at,
            "started_pid": self.started_pid,
            "started_host": self.started_host,
            "fingerprint": list(self.fingerprint),
            "content_changed": self.content_changed,
        }
