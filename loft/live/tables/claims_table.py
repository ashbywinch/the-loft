"""The claim rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ClaimsTable(Table):
    """The claim rows — the review queue."""

    TABLE = "claims"
    ID_COLUMN = "claim_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "claim_id",
        "origin_kind",
        "origin_id",
        "subject_kind",
        "subject_id",
        "phase",
        "state",
        "evidence_sha",
        "event_seq",
    )

    def rows(self) -> list[sqlite3.Row]:
        """Every claim, in the order it entered the queue."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM {self.TABLE} ORDER BY event_seq, claim_id"
        ).fetchall()

    def open_claims(self) -> list[sqlite3.Row]:
        """The claims still waiting on a reviewer, oldest first."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM {self.TABLE} WHERE state = 'open' ORDER BY event_seq, claim_id"
        ).fetchall()

    def for_origin(self, origin_kind: str, origin_id: str) -> list[sqlite3.Row]:
        """The claim rows one origin has raised, oldest first."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM {self.TABLE} "
            "WHERE origin_kind = ? AND origin_id = ? ORDER BY event_seq, claim_id",
            (origin_kind, origin_id),
        ).fetchall()

    def open_for_subject(self, subject_kind: str, subject_id: str) -> list[sqlite3.Row]:
        """The open claims naming one subject, oldest first."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM {self.TABLE} "
            "WHERE subject_kind = ? AND subject_id = ? AND state = 'open' ORDER BY event_seq, claim_id",
            (subject_kind, subject_id),
        ).fetchall()
