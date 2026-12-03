"""The organisation rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class OrgsTable(Table):
    """The organisation rows."""

    TABLE = "orgs"
    ID_COLUMN = "org_id"
    COLUMNS = (
        "org_id",
        "name",
        "address",
        "branch",
        "note",
        "status",
        "basis_json",
        "aliases_json",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )
