"""The account mirror."""

from __future__ import annotations

from loft.live.tables.table import Table


class AccountsTable(Table):
    """The account mirror."""

    TABLE = "accounts"
    ID_COLUMN = "account_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "account_id",
        "person_id",
        "email",
        "role",
        "created_at",
        "disabled_at",
    )
