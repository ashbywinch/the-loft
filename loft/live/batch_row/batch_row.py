"""BatchRow."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, ClassVar

from loft.live.batch_row.batch_state import BatchState
from loft.live.person_row import RowPosition


class BatchRow:
    """The batch/scan row mapping."""

    COLUMNS: ClassVar[tuple[str, ...]] = (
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

    @classmethod
    def to_values(cls, batch: BatchState, position: RowPosition) -> tuple[Any, ...]:
        return (
            batch.batch_id,
            batch.label or None,
            batch.source or None,
            batch.path,
            batch.status,
            batch.arrived_at or None,
            batch.started_at or None,
            batch.started_pid,
            batch.started_host or None,
            json.dumps(batch.fingerprint) if batch.fingerprint else None,
            1 if batch.content_changed else 0,
            position.version,
            position.event_no,
            position.event_seq,
            position.updated_at,
        )

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> BatchState:
        return BatchState(
            batch_id=row["batch_id"],
            label=row["label"] or "",
            source=row["source"] or "",
            path=row["path"],
            status=row["status"],
            arrived_at=row["arrived_at"] or "",
            started_at=row["started_at"] or "",
            started_pid=row["started_pid"] or 0,
            started_host=row["started_host"] or "",
            fingerprint=list(json.loads(row["fingerprint_json"] or "[]")),
            content_changed=bool(row["content_changed"]),
            version=row["version"],
        )
