"""A review session's transcript rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class ReviewMessagesTable(Table):
    """A review session's transcript rows."""

    TABLE = "review_messages"
    ID_COLUMN = "session_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("session_id", "ordinal")
    COLUMNS = (
        "session_id",
        "ordinal",
        "role",
        "actor_person_id",
        "text",
        "thinking_sha",
        "at",
        "event_seq",
    )

    def for_session(self, session_id: str) -> list[sqlite3.Row]:
        """The session's messages in ordinal order."""
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM review_messages
                WHERE session_id = ? ORDER BY ordinal""",
            (session_id,),
        ).fetchall()

    def thinking_sha(self, session_id: str, ordinal: int) -> str | None:
        """The message's stored reasoning sha, or None."""
        row = self.connection.execute(
            "SELECT thinking_sha FROM review_messages WHERE session_id = ? AND ordinal = ?",
            (session_id, ordinal),
        ).fetchone()
        return None if row is None else row["thinking_sha"]

    def clear_for_session(self, session_id: str) -> None:
        """Remove the session's messages before its replacement writes."""
        self.connection.execute("DELETE FROM review_messages WHERE session_id = ?", (session_id,))
