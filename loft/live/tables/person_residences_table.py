"""A person's residence edges."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class PersonResidencesTable(Table):
    """A person's residence edges."""

    TABLE = "person_residences"
    ID_COLUMN = "person_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("person_id", "place_id", "from_date")
    COLUMNS = (
        "person_id",
        "place_id",
        "date_json",
        "from_date",
        "to_date",
        "from_precision",
        "to_precision",
        "status",
        "basis_json",
    )

    def for_person(self, person_id: str) -> list[sqlite3.Row]:
        """The person's residences, in the order they were written."""
        return self.connection.execute(
            """SELECT place_id, from_date, to_date, status, basis_json
               FROM person_residences WHERE person_id = ? ORDER BY rowid""",
            (person_id,),
        ).fetchall()

    def for_place(self, place_id: str) -> list[sqlite3.Row]:
        """The residences naming one place, by person."""
        return self.connection.execute(
            "SELECT person_id, place_id FROM person_residences WHERE place_id = ? ORDER BY person_id",
            (place_id,),
        ).fetchall()

    def clear_for_person(self, person_id: str) -> None:
        """Remove the person's residences before its replacement writes."""
        self._clear("person_id", person_id)
