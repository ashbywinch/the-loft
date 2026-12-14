"""One outbox command: who asked, what work, and how it ended."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Any, ClassVar


@dataclass(frozen=True)
class CommandState:
    """A remote command's row: the actor, the work item and the outcome.

    The row is the local copy of the Worker's outbox entry: `received` inserts
    it pending, `applied` or `rejected` moves its outcome. A command is one
    row, not a version chain (TECHSPEC/05 §18.2)."""

    OUTCOMES: ClassVar[tuple[str, ...]] = ("pending", "applied", "parked", "rejected")
    # the terminal outcomes a rejection event may state; a command the laptop
    # understands but cannot apply is parked, one it refuses is rejected
    REJECTION_OUTCOMES: ClassVar[tuple[str, ...]] = ("parked", "rejected")

    command_id: str
    actor_kind: str
    actor_id: str
    kind: str
    received_at: str
    base_version: int | None
    payload: str
    outcome: str
    reason: str = ""
    event_seq: int = 0

    def __post_init__(self) -> None:
        if self.actor_kind not in ("person", "system"):
            raise ValueError(f"unknown command actor kind: {self.actor_kind!r}")
        if self.outcome not in CommandState.OUTCOMES:
            raise ValueError(f"unknown command outcome: {self.outcome!r}")
        if not self.command_id.strip():
            raise ValueError("a command needs an id")

    @classmethod
    # lucidlint: ignore record-shape the event row wire; the events table is the contract
    def received(cls, event: dict[str, Any]) -> CommandState:
        """The row a `received` event inserts: the actor from the event, the
        work item from the payload, the moment from the event's recorded_at."""
        item = json.loads(str(event["payload"]))
        return cls(
            command_id=str(event["entity_id"]),
            actor_kind=str(event["actor_kind"]),
            actor_id=str(event["actor_id"]),
            kind=str(item["kind"]),
            received_at=str(event["recorded_at"]),
            base_version=None if item.get("base_version") is None else int(item["base_version"]),
            payload=json.dumps(item.get("payload"), sort_keys=True, separators=(",", ":"), ensure_ascii=False),
            outcome="pending",
            event_seq=int(event["seq"]),
        )

    # lucidlint: ignore record-shape the event row wire; the events table is the contract
    def resolved(self, event: dict[str, Any]) -> CommandState:
        """The row after an `applied` or `rejected` event moves its outcome."""
        event_type = str(event["event_type"])
        if event_type == "applied":
            return replace(self, outcome="applied", reason="", event_seq=int(event["seq"]))
        note = json.loads(str(event["payload"]))
        if "outcome" not in note:
            raise ValueError(f"a rejected command {self.command_id} needs its outcome (parked|rejected)")
        outcome = str(note["outcome"])
        if outcome not in CommandState.REJECTION_OUTCOMES:
            raise ValueError(f"unknown command rejection outcome: {outcome!r}")
        return replace(self, outcome=outcome, reason=str(note.get("reason") or ""), event_seq=int(event["seq"]))

    @property
    def is_open(self) -> bool:
        return self.outcome == "pending"
