"""One remote command handed to the laptop's write seam."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CommandRequest:
    """The immutable command the Worker's outbox stored.

    ``actor`` is the person id the Worker resolved from the account; an empty
    actor is rejected at the seam (the account is not linked yet)."""

    command_id: str
    actor: str
    kind: str
    target_id: str
    payload: dict[str, Any]
    base_version: int | None = None

    def __post_init__(self) -> None:
        if not self.command_id.strip():
            raise ValueError("a command needs an id")
        if not self.kind.strip():
            raise ValueError(f"command {self.command_id} needs a kind")
        if not self.target_id.strip():
            raise ValueError(f"command {self.command_id} needs a target id")

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> CommandRequest:
        """Parse the local service body; shape errors raise ValueError."""
        command_id = raw.get("command_id")
        if not isinstance(command_id, str) or not command_id.strip():
            raise ValueError("command_id must be a non-empty string")
        actor = raw.get("actor", "")
        if not isinstance(actor, str):
            raise ValueError("actor must be a string")
        kind = raw.get("kind")
        if not isinstance(kind, str) or not kind.strip():
            raise ValueError("kind must be a non-empty string")
        target_id = raw.get("target_id")
        if not isinstance(target_id, str) or not target_id.strip():
            raise ValueError("target_id must be a non-empty string")
        payload = raw.get("payload")
        if not isinstance(payload, Mapping):
            raise ValueError("payload must be a JSON object")
        base_version = raw.get("base_version")
        if base_version is not None and (
            isinstance(base_version, bool) or not isinstance(base_version, int) or base_version < 0
        ):
            raise ValueError("base_version must be a non-negative integer or null")
        return cls(
            command_id=command_id,
            actor=actor,
            kind=kind,
            target_id=target_id,
            payload=dict(payload),
            base_version=base_version,
        )
