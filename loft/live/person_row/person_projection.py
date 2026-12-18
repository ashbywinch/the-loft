"""PersonProjection."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from loft.live.errors import StaleVersion
from loft.live.identity_map import date_value
from loft.live.person_row.from_row import from_row
from loft.live.person_row.row_position import RowPosition
from loft.live.person_row.to_row import to_row
from loft.live.projection import Projection
from loft.live.tables import PeopleTable, PersonResidencesTable
from loft.records.records import Person


class PersonProjection(Projection[Person, PeopleTable]):
    """One connection's person rows: the reader, the guarded writer and the
    delete — the items' and pages' projection shape."""

    TABLE_CLASS = PeopleTable
    residences: PersonResidencesTable

    def __init__(self, connection: sqlite3.Connection) -> None:
        super().__init__(connection)
        self.residences = PersonResidencesTable(connection)

    def get(self, person_id: str) -> Person | None:
        """The person a projection row holds, or None."""
        row = self.table.select(person_id)
        if row is None:
            return None
        return from_row(row, self._residences(person_id))

    def write(self, person: Person, position: RowPosition, *, base: int | None) -> None:
        """Upsert the row behind the version guard, with its residences, as one unit.

        A zero-row result means the row moved or is gone: both are
        ``StaleVersion``, carrying the row as it now stands (``None`` when it
        is gone). ``People.save`` refuses a gone row as ``NotFound`` before it
        gets here, so a caller meets ``StaleVersion`` only for a version that
        changed underneath it.
        """
        with _one_transaction(self.connection):
            if not self.table.upsert(to_row(person, position), base=base):
                raise StaleVersion(current=self.get(person.id), base=base)
            self._replace_residences(person)

    def delete(self, person_id: str) -> None:
        """Remove the person and their residences — the delete determination,
        one unit: a refused person delete keeps the residences it would have
        orphaned."""
        with _one_transaction(self.connection):
            self.residences.clear_for_person(person_id)
            self.table.delete(person_id)

    def _replace_residences(self, person: Person) -> None:
        """Make the stored rows match the record's tuple: the record is the
        truth, so a residence it no longer lists is removed rather than left
        behind, and one it lists is written with the basis the record carries.
        """
        self.residences.clear_for_person(person.id)
        for residence in person.residence:
            place = str(residence.get("place", ""))
            start = str(residence.get("from", ""))
            end = str(residence.get("to", ""))
            status = str(residence.get("status", "confirmed"))
            # The residence's own basis, when its record carries one — writing
            # None unconditionally would drop provenance on every update.
            basis = residence.get("basis")
            self.residences.insert(
                (
                    person.id,
                    place,
                    json.dumps(date_value(start, "period", end or None).to_dict(), sort_keys=True),
                    start,
                    end or None,
                    _precision_of(start),
                    _precision_of(end) if end else None,
                    status,
                    json.dumps(basis, sort_keys=True) if basis else None,
                )
            )

    # lucidlint: ignore record-shape the _residences row wire; the identity table's columns
    def _residences(self, person_id: str) -> list[dict[str, Any]]:
        """The person's residences as their records carried them.

        A residence's basis round-trips: the column is written from the record
        and read back here, so an update neither invents nor loses provenance.
        """
        rows = self.residences.for_person(person_id)
        residences: list[dict[str, Any]] = []
        for row in rows:
            # lucidlint: ignore record-shape the _residences row wire; the keys are the table's columns
            residence: dict[str, Any] = {
                "place": row["place_id"],
                "from": row["from_date"],
                "to": row["to_date"] or "",
                "status": row["status"],
            }
            if row["basis_json"]:
                residence["basis"] = json.loads(row["basis_json"])
            residences.append(residence)
        return residences


def _precision_of(text: str) -> str:
    return {4: "year", 7: "month", 10: "exact"}.get(len(text.strip()), "year")


@contextmanager
def _one_transaction(connection: sqlite3.Connection) -> Iterator[None]:
    """Make the statements inside land together, or not at all.

    The connection is autocommit; a caller already inside a transaction is
    joined, never nested. This guard rolls back only when it opened the
    transaction itself.
    """
    owns = not connection.in_transaction
    if owns:
        connection.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        if owns:
            connection.execute("ROLLBACK")
        raise
    else:
        if owns:
            connection.execute("COMMIT")
