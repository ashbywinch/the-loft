"""Jobs — the machine-work collection: queued, running, done or failed.

TECHSPEC/05 §18: the table is operational, rebuilt from the `job/*` events,
never truth. A page's re-read opens a running row; its completion or failure
closes it; the exporter turns the latest row per page into the old
`.jobs.json` the review surface polls.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from uuid import uuid4

from loft.live.errors import Conflict, NotFound
from loft.live.job_row import JobProjection, JobState, JobStatus
from loft.live.person_row import RowPosition
from loft.live.repository import Repository


def _now() -> str:
    return datetime.now(UTC).isoformat()


class Jobs(Repository[JobState]):
    """The jobs collection: read through the store, write through a change."""

    PROJECTION = JobProjection
    KIND = "job"

    def latest(self, entity_kind: str, entity_id: str) -> JobState | None:
        """The most recent job for one entity."""
        return self.projection.latest(entity_kind, entity_id)

    def running(self) -> tuple[JobState, ...]:
        """Every job still running — a restart's demotion input."""
        return self.projection.running()

    def latest_for_batch(self, batch_id: str) -> tuple[JobState, ...]:
        """The latest job for every page of one batch."""
        return self.projection.latest_for_batch(batch_id)

    def start(self, *, kind: str, entity_kind: str, entity_id: str) -> JobState:
        """Open one running job for an entity — one change."""
        job = JobState(
            job_id=uuid4().hex,
            kind=kind,
            entity_kind=entity_kind,
            entity_id=entity_id,
            status="running",
            attempts=1,
            updated_at=_now(),
        )
        return self._transition(job, "started")

    def finish(self, job_id: str) -> JobState:
        """Close one running job as done — one change."""
        return self._close(job_id, status="done", event_type="finished", error="")

    def fail(self, job_id: str, error: str) -> JobState:
        """Close one running job as failed — one change."""
        return self._close(job_id, status="failed", event_type="failed", error=error)

    def _close(self, job_id: str, *, status: JobStatus, event_type: str, error: str) -> JobState:
        """Close a running job; a job already closed is a no-op, so a duplicate
        completion cannot write a second change."""
        current = self.get(job_id)
        if current is None:
            raise NotFound(f"no job {job_id}")
        if current.status in ("done", "failed"):
            return current
        return self._transition(
            replace(current, status=status, last_error=error, updated_at=_now()),
            event_type,
        )

    def _transition(self, job: JobState, event_type: str) -> JobState:
        change = self.change
        if change is None:
            raise Conflict("jobs writes need a change")
        event = change.append(
            entity_kind="job",
            entity_id=job.job_id,
            event_type=event_type,
            entity_version=None,
            payload=json.dumps(job.to_dict(), sort_keys=True),
        )
        position = RowPosition(
            version=0,
            event_no=int(event["event_no"]),
            event_seq=int(event["seq"]),
            updated_at=str(event["recorded_at"]),
        )
        saved = replace(job, event_seq=position.event_seq, updated_at=position.updated_at)
        self.projection.write(saved, position)
        return saved
