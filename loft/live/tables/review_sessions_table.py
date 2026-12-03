"""The review-session rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class ReviewSessionsTable(Table):
    """The review-session rows."""

    TABLE = "review_sessions"
    ID_COLUMN = "session_id"
    COLUMNS = (
        "session_id",
        "kind",
        "subject_kind",
        "subject_id",
        "actor_person_id",
        "status",
        "current_attempt",
        "closed_at",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )
