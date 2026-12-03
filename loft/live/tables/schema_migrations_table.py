"""The applied migrations."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class SchemaMigrationsTable(Table):
    """The applied migrations."""

    TABLE = "schema_migrations"
    ID_COLUMN = "version"
    VERSION_COLUMN = None
    COLUMNS = (
        "version",
        "applied_at",
        "app_version",
        "sql_sha256",
        "note",
    )

    def all_by_version(self) -> list[sqlite3.Row]:
        """Every migration in version order — the backup's migration leg."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM schema_migrations ORDER BY version"
        ).fetchall()
