"""JobProjection — the jobs table's reader and writer."""

from __future__ import annotations

import sqlite3
from typing import cast

from loft.live.job_row.job_state import JobState, JobStatus
from loft.live.person_row import RowPosition
from loft.live.projection import Projection
from loft.live.tables import JobsTable


class JobProjection(Projection[JobState, JobsTable]):
    """One connection's jobs rows."""

    TABLE_CLASS = JobsTable

    def get(self, job_id: str) -> JobState | None:
        row = self.table.select(job_id)
        return None if row is None else self._job(row)

    def latest(self, entity_kind: str, entity_id: str) -> JobState | None:
        """The most recent job for one entity — the page's current job."""
        row = self.table.latest(entity_kind, entity_id)
        return None if row is None else self._job(row)

    def running(self) -> tuple[JobState, ...]:
        """Every job still running — the restart demotion's input."""
        return tuple(self._job(row) for row in self.table.running())

    def latest_for_batch(self, batch_id: str) -> tuple[JobState, ...]:
        """The latest job for every page of one batch."""
        return tuple(self._job(row) for row in self.table.latest_for_batch(batch_id))

    def write(self, job: JobState, position: RowPosition) -> None:
        self.table.replace(
            (
                job.job_id,
                job.kind,
                job.entity_kind,
                job.entity_id,
                job.status,
                job.attempts,
                job.lease_owner,
                job.lease_until,
                job.last_error,
                position.event_seq,
                position.updated_at,
            )
        )

    @staticmethod
    def _job(row: sqlite3.Row) -> JobState:
        return JobState(
            job_id=str(row["job_id"]),
            kind=str(row["kind"]),
            entity_kind=str(row["entity_kind"]),
            entity_id=str(row["entity_id"]),
            status=cast(JobStatus, row["status"]),  # the table's CHECK is the proof
            attempts=int(row["attempts"]),
            lease_owner=str(row["lease_owner"] or ""),
            lease_until=str(row["lease_until"] or ""),
            last_error=str(row["last_error"] or ""),
            updated_at=str(row["updated_at"]),
            event_seq=int(row["event_seq"]),
        )
