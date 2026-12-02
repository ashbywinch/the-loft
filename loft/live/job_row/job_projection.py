"""JobProjection — the jobs table's reader and writer."""

from __future__ import annotations

import sqlite3
from typing import ClassVar, cast

from loft.live.job_row.job_state import JobState, JobStatus
from loft.live.person_row import RowPosition
from loft.live.projection import Projection


class JobProjection(Projection[JobState]):
    """One connection's jobs rows."""

    TABLE = "jobs"
    ID_COLUMN = "job_id"
    VERSION_COLUMN = "event_seq"

    COLUMNS: ClassVar[tuple[str, ...]] = (
        "job_id",
        "kind",
        "entity_kind",
        "entity_id",
        "status",
        "attempts",
        "lease_owner",
        "lease_until",
        "last_error",
        "event_seq",
        "updated_at",
    )

    def get(self, job_id: str) -> JobState | None:
        row = self.connection.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return None if row is None else self._job(row)

    def latest(self, entity_kind: str, entity_id: str) -> JobState | None:
        """The most recent job for one entity — the page's current job."""
        row = self.connection.execute(
            """SELECT * FROM jobs WHERE entity_kind = ? AND entity_id = ?
               ORDER BY event_seq DESC LIMIT 1""",
            (entity_kind, entity_id),
        ).fetchone()
        return None if row is None else self._job(row)

    def running(self) -> tuple[JobState, ...]:
        """Every job still running — the restart demotion's input."""
        rows = self.connection.execute("SELECT * FROM jobs WHERE status = 'running' ORDER BY event_seq").fetchall()
        return tuple(self._job(row) for row in rows)

    def latest_for_batch(self, batch_id: str) -> tuple[JobState, ...]:
        """The latest job for every page of one batch."""
        rows = self.connection.execute(
            """SELECT * FROM jobs
               WHERE entity_kind = 'page' AND entity_id LIKE ?
                 AND event_seq = (
                   SELECT MAX(newer.event_seq) FROM jobs newer
                   WHERE newer.entity_kind = jobs.entity_kind AND newer.entity_id = jobs.entity_id
                 )
               ORDER BY entity_id""",
            (f"{batch_id}/%",),
        ).fetchall()
        return tuple(self._job(row) for row in rows)

    def write(self, job: JobState, position: RowPosition) -> None:
        self.connection.execute(
            f"""INSERT INTO jobs ({", ".join(self.COLUMNS)}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (job_id) DO UPDATE SET
                  status = excluded.status, attempts = excluded.attempts,
                  lease_owner = excluded.lease_owner, lease_until = excluded.lease_until,
                  last_error = excluded.last_error, event_seq = excluded.event_seq,
                  updated_at = excluded.updated_at""",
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
            ),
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
