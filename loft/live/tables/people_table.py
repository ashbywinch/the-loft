"""The person rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class PeopleTable(Table):
    """The person rows."""

    TABLE = "people"
    ID_COLUMN = "person_id"
    COLUMNS = (
        "person_id",
        "name",
        "years",
        "relation",
        "bio",
        "email",
        "pronouns",
        "hue",
        "status",
        "dob_json",
        "dod_json",
        "aliases_json",
        "occupations_json",
        "basis_json",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )
