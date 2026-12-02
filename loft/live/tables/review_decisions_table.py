"""A review session's decision rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ReviewDecisionsTable(Table):
    """A review session's decision rows."""

    TABLE = "review_decisions"
    ID_COLUMN = "session_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("session_id", "ordinal")
    COLUMNS = (
        "session_id",
        "ordinal",
        "subject_kind",
        "subject_id",
        "decision",
        "basis_json",
        "actor_person_id",
        "at",
        "event_seq",
    )

    def for_session(self, session_id: str) -> list[sqlite3.Row]:
        """The session's decisions in ordinal order."""
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM review_decisions
                WHERE session_id = ? ORDER BY ordinal""",
            (session_id,),
        ).fetchall()

    def clear_for_session(self, session_id: str) -> None:
        """Remove the session's decisions before its replacement writes."""
        self.connection.execute("DELETE FROM review_decisions WHERE session_id = ?", (session_id,))
