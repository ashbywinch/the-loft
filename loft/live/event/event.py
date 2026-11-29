"""Event."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Event:
    """One event row: the fifteen frozen columns, their sha256 and the row's seq."""

    event_id: str
    change_id: str
    entity_kind: str
    entity_id: str
    event_no: int
    entity_version: int | None
    event_type: str
    payload: str
    payload_schema: int
    recorded_at: str
    actor_kind: str
    actor_id: str
    command_id: str | None
    app_version: str
    prev_hash: str | None
    hash: str
    seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "change_id": self.change_id,
            "entity_kind": self.entity_kind,
            "entity_id": self.entity_id,
            "event_no": self.event_no,
            "entity_version": self.entity_version,
            "event_type": self.event_type,
            "payload": self.payload,
            "payload_schema": self.payload_schema,
            "recorded_at": self.recorded_at,
            "actor_kind": self.actor_kind,
            "actor_id": self.actor_id,
            "command_id": self.command_id,
            "app_version": self.app_version,
            "prev_hash": self.prev_hash,
            "hash": self.hash,
            "seq": self.seq,
        }
