"""The event log's hash recipe — one frozen column list, never `SELECT *`.

TECHSPEC/05 §18.2: `hash = sha256(canonical(event))` over the fifteen frozen
columns, with the *stored* payload string (not a re-serialisation). Adding a
column in a migration leaves historical hashes valid.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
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


class EventHash:
    """The one frozen column list the event hash is taken over."""

    COLUMNS: tuple[str, ...] = (
        "event_id",
        "change_id",
        "entity_kind",
        "entity_id",
        "event_no",
        "entity_version",
        "event_type",
        "payload",
        "payload_schema",
        "recorded_at",
        "actor_kind",
        "actor_id",
        "command_id",
        "app_version",
        "prev_hash",
    )


def canonical_event(record: Mapping[str, Any]) -> str:
    """The canonical JSON the hash is taken over — sorted keys, no spaces."""
    return json.dumps(
        {column: record[column] for column in EventHash.COLUMNS},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def event_hash(record: Mapping[str, Any]) -> str:
    """The event's sha256 over the frozen columns."""
    return hashlib.sha256(canonical_event(record).encode("utf-8")).hexdigest()
