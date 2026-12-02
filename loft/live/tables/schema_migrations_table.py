"""The applied migrations."""

from __future__ import annotations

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
