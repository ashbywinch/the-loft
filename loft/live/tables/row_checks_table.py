"""The per-row review checks."""

from __future__ import annotations

from loft.live.tables.table import Table


class RowChecksTable(Table):
    """The per-row review checks."""

    TABLE = "row_checks"
    ID_COLUMN = "page_id"
    VERSION_COLUMN = None
    CONFLICT_COLUMNS = ("page_id", "ordinal", "reviewer_person_id")
    COLUMNS = (
        "page_id",
        "ordinal",
        "reviewer_person_id",
        "state",
        "at",
        "event_seq",
    )
