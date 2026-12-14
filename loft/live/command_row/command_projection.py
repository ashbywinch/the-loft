"""CommandProjection — the outbox rows' reader and replay."""

from __future__ import annotations

import sqlite3
from typing import Any

from loft.live.command_row.command_state import CommandState
from loft.live.projection import Projection
from loft.live.tables import CommandsTable


class CommandProjection(Projection[CommandState, CommandsTable]):
    """One connection's command rows: the outbox list and the event replay."""

    TABLE_CLASS = CommandsTable

    def get(self, command_id: str) -> CommandState | None:
        row = self.table.select(command_id)
        return None if row is None else self._command(row)

    def all(self) -> tuple[CommandState, ...]:
        """Every command, oldest first — the operator's outbox list."""
        return tuple(self._command(row) for row in self.table.all_in_rowid_order())

    # lucidlint: ignore record-shape the event row wire; the events table is the contract
    def replay(self, event: dict[str, Any]) -> None:
        """Apply one `command/*` event: `received` inserts the row, `applied`
        or `rejected` moves it. An outcome with no received row has no outbox
        entry to move (an applied marker alone is not a command), and is
        skipped rather than invented."""
        event_type = str(event["event_type"])
        if event_type == "received":
            self._write(CommandState.received(event))
            return
        current = self.get(str(event["entity_id"]))
        if current is None:
            return
        self._write(current.resolved(event))

    def _write(self, command: CommandState) -> None:
        self.table.replace(
            (
                command.command_id,
                command.actor_kind,
                command.actor_id,
                command.kind,
                command.received_at,
                command.base_version,
                command.payload,
                command.outcome,
                command.event_seq,
                command.reason,
            )
        )

    @staticmethod
    def _command(row: sqlite3.Row) -> CommandState:
        return CommandState(
            command_id=row["command_id"],
            actor_kind=row["actor_kind"],
            actor_id=row["actor_id"],
            kind=row["kind"],
            received_at=row["received_at"],
            base_version=row["base_version"],
            payload=row["payload_json"] or "",
            outcome=row["outcome"],
            reason=row["reason"] or "",
            event_seq=row["event_seq"],
        )
