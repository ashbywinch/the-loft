"""The theme rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class ThemesTable(Table):
    """The theme rows."""

    TABLE = "themes"
    ID_COLUMN = "theme_id"
    COLUMNS = (
        "theme_id",
        "title",
        "subtitle",
        "seeded",
        "status",
        "basis_json",
        "body_json",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )
