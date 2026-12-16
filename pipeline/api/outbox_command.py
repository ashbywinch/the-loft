"""One immutable command pulled from the Worker's outbox."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class OutboxCommand:
    """One D1 outbox row as the laptop's internal pull returns it."""

    seq: int
    command_id: str
    actor_account_id: str
    actor_person_id: str | None
    kind: str
    target_kind: str
    target_id: str
    payload: dict[str, Any]
    base_version: int | None
    outcome: str = "pending"
    reason: str = ""
    received_at: str = ""
    applied_at: str | None = None

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> OutboxCommand:
        """Validate the internal outbox wire; corrupt rows fail loudly."""
        seq = raw.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            raise ValueError(f"outbox command seq must be a non-negative integer: {seq!r}")
        command_id = raw.get("command_id")
        if not isinstance(command_id, str) or not command_id.strip():
            raise ValueError("outbox command needs a command_id")
        payload = raw.get("payload")
        if not isinstance(payload, Mapping):
            raise ValueError(f"command {command_id} payload must be an object")
        base_version = raw.get("base_version")
        if base_version is not None and (
            isinstance(base_version, bool) or not isinstance(base_version, int) or base_version < 0
        ):
            raise ValueError(f"command {command_id} base_version must be an integer or null")
        actor_account_id = raw.get("actor_account_id")
        if not isinstance(actor_account_id, str) or not actor_account_id.strip():
            raise ValueError(f"command {command_id} needs an actor_account_id")
        actor_person_id = raw.get("actor_person_id")
        if actor_person_id is not None and not isinstance(actor_person_id, str):
            raise ValueError(f"command {command_id} actor_person_id must be a string or null")
        kind = raw.get("kind")
        target_kind = raw.get("target_kind")
        target_id = raw.get("target_id")
        if not all(isinstance(value, str) and value for value in (kind, target_kind, target_id)):
            raise ValueError(f"command {command_id} is missing a kind or target")
        outcome = raw.get("outcome", "pending")
        reason = raw.get("reason")
        if reason is None:
            reason = ""
        received_at = raw.get("received_at", "")
        applied_at = raw.get("applied_at")
        if not isinstance(outcome, str) or not isinstance(reason, str):
            raise ValueError(f"command {command_id} has a malformed outcome or reason")
        if not isinstance(received_at, str) or (applied_at is not None and not isinstance(applied_at, str)):
            raise ValueError(f"command {command_id} has malformed timestamps")
        return cls(
            seq=seq,
            command_id=command_id,
            actor_account_id=actor_account_id,
            actor_person_id=actor_person_id,
            kind=str(kind),
            target_kind=str(target_kind),
            target_id=str(target_id),
            payload=dict(payload),
            base_version=base_version,
            outcome=outcome,
            reason=reason,
            received_at=received_at,
            applied_at=applied_at,
        )
