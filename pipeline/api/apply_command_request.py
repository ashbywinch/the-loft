"""The body the laptop's local service receives to apply one outbox command."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pipeline.api.outbox_command import OutboxCommand


@dataclass(frozen=True)
class ApplyCommandRequest:
    """One command's fields as the `/internal/commands/apply` wire carries them."""

    command_id: str
    actor: str
    kind: str
    target_id: str
    payload: dict[str, Any]
    base_version: int | None

    @classmethod
    def from_command(cls, command: OutboxCommand) -> ApplyCommandRequest:
        return cls(
            command_id=command.command_id,
            actor=command.actor_person_id or "",
            kind=command.kind,
            target_id=command.target_id,
            payload=command.payload,
            base_version=command.base_version,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "command_id": self.command_id,
            "actor": self.actor,
            "kind": self.kind,
            "target_id": self.target_id,
            "payload": self.payload,
            "base_version": self.base_version,
        }
