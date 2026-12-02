"""The remote-command rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class CommandsTable(Table):
    """The remote-command rows."""

    TABLE = "commands"
    ID_COLUMN = "command_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "command_id",
        "actor_kind",
        "actor_id",
        "kind",
        "received_at",
        "base_version",
        "payload_json",
        "outcome",
        "event_seq",
        "reason",
    )
