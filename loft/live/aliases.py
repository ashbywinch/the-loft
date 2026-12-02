"""The alias projection — a merged id redirects to its survivor.

TECHSPEC/05 §18.2: a `merged` event names `merged_into`, and the `aliases`
projection resolves the loser to the survivor. The projection is a fold of
`merged`/`unmerged` events; B1 writes the merge half and read consumers use
it to exclude the loser from browse and the compatibility export.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from loft.live.tables import AliasesTable


@dataclass(frozen=True)
class Alias:
    """One merged id and the record it now resolves to."""

    loser_kind: str
    loser_id: str
    survivor_kind: str
    survivor_id: str
    event_seq: int


class Aliases:
    """The alias projection's read side (the write lives in the merge verb)."""

    table: AliasesTable

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection: sqlite3.Connection = connection
        self.table = AliasesTable(connection)

    def all(self) -> tuple[Alias, ...]:
        return tuple(
            Alias(
                loser_kind=row["loser_kind"],
                loser_id=row["loser_id"],
                survivor_kind=row["survivor_kind"],
                survivor_id=row["survivor_id"],
                event_seq=row["event_seq"],
            )
            for row in self.table.ordered()
        )

    def get(self, entity_kind: str, entity_id: str) -> str | None:
        return self.table.survivor(entity_kind, entity_id)

    def losers(self, entity_kind: str) -> frozenset[str]:
        return self.table.losers(entity_kind)

    def write(
        self,
        *,
        loser_kind: str,
        loser_id: str,
        survivor_kind: str,
        survivor_id: str,
        event_seq: int,
    ) -> None:
        """Record one redirect (the merge verb's projection write)."""
        self.table.replace((loser_kind, loser_id, survivor_kind, survivor_id, event_seq))
