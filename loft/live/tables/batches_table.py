"""The batch rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class BatchesTable(Table):
    """The batch rows."""

    TABLE = "batches"
    ID_COLUMN = "batch_id"
    COLUMNS = (
        "batch_id",
        "label",
        "source",
        "path",
        "status",
        "arrived_at",
        "started_at",
        "started_pid",
        "started_host",
        "fingerprint_json",
        "content_changed",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )
