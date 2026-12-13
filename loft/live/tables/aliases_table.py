"""The alias projection: a merged id redirects to its survivor."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class AliasesTable(Table):
    """The alias projection: a merged id redirects to its survivor."""

    TABLE = "aliases"
    ID_COLUMN = "loser_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("loser_kind", "loser_id")
    COLUMNS = (
        "loser_kind",
        "loser_id",
        "survivor_kind",
        "survivor_id",
        "event_seq",
    )

    def ordered(self) -> list[sqlite3.Row]:
        """Every alias in loser (kind, id) order — the export's order."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM aliases ORDER BY loser_kind, loser_id"
        ).fetchall()

    def survivor(self, entity_kind: str, entity_id: str) -> str | None:
        """The id a merged record resolves to, or None."""
        row = self.connection.execute(
            "SELECT survivor_id FROM aliases WHERE loser_kind = ? AND loser_id = ?",
            (entity_kind, entity_id),
        ).fetchone()
        return None if row is None else str(row["survivor_id"])

    def losers(self, entity_kind: str) -> frozenset[str]:
        """Every merged id of one kind."""
        rows = self.connection.execute("SELECT loser_id FROM aliases WHERE loser_kind = ?", (entity_kind,)).fetchall()
        return frozenset(str(row["loser_id"]) for row in rows)

    def delete_kind(self, entity_kind: str) -> None:
        """Remove every alias of one kind — the rebuild's drop."""
        self._clear("loser_kind", entity_kind)

    def delete_alias(self, loser_kind: str, loser_id: str) -> None:
        """Drop one redirect — the unmerge's write and the rebuild's replay."""
        self.connection.execute(
            "DELETE FROM aliases WHERE loser_kind = ? AND loser_id = ?",
            (loser_kind, loser_id),
        )
