"""The account mirror."""

from __future__ import annotations

import sqlite3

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

    def for_email(self, email: str) -> sqlite3.Row | None:
        """The account row holding one email (the mirror stores it folded)."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM {self.TABLE} WHERE email = ?",
            (email,),
        ).fetchone()
