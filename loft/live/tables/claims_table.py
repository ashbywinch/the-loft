"""The claim rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class ClaimsTable(Table):
    """The claim rows."""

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
