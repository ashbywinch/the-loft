"""The sync high-water marks."""

from __future__ import annotations

from loft.live.tables.table import Table


class SyncStateTable(Table):
    """The sync high-water marks."""

    TABLE = "sync_state"
    ID_COLUMN = "name"
    VERSION_COLUMN = None
    COLUMNS = (
        "name",
        "seq",
        "at",
        "value",
    )
