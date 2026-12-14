"""The commands collection — the remote outbox's local list.

TECHSPEC/05 §18.5: a remote command is one row, not a version chain. The
Worker's drain writes `received` when it hands the command over; the laptop's
apply writes `applied`, or `rejected` with a parked/rejected outcome. The
projection is a fold of those events, so a rebuild reproduces the list.
"""

from __future__ import annotations

import sqlite3

from loft.live.command_row import CommandProjection, CommandState
from loft.live.repository import Repository


class Commands(Repository[CommandState]):
    """The outbox list: read through the store."""

    PROJECTION = CommandProjection
    KIND = "command"

    def __init__(self, connection: sqlite3.Connection) -> None:
        super().__init__(connection)

    def all(self) -> tuple[CommandState, ...]:
        return self.projection.all()

    def open_commands(self) -> tuple[CommandState, ...]:
        """The commands still waiting on the laptop, oldest first."""
        return tuple(command for command in self.all() if command.is_open)
