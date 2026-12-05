"""Jobs — the machine-work collection: queued, running, done or failed.

TECHSPEC/05 §18: the table is operational, rebuilt from the `job/*` events,
never truth. A page's re-read opens a running row; its completion or failure
closes it; the exporter turns the latest row per page into the old
`.jobs.json` the review surface polls.

C2 makes the row a **lease**: the worker that claims a job holds it until
`lease_until`, and a killed pass's lease expires so the next pass can take the
work over. `attempts` counts the claims, so a failure is visible and retried a
bounded number of times rather than silently forever.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from loft.live.errors import Conflict, LeaseLost, NotFound
from loft.live.job_row import JobClaim, JobProjection, JobState, JobStatus
from loft.live.person_row import RowPosition
from loft.live.repository import Repository


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _expiry(now: str, ttl_seconds: int) -> str:
    return (datetime.fromisoformat(now) + timedelta(seconds=ttl_seconds)).isoformat()


# lucidlint: ignore latent-class TECHSPEC §19.6 one repository per entity family
class Jobs(Repository[JobState]):
    """The jobs collection: read through the store, write through a change."""

    PROJECTION = JobProjection
    KIND = "job"

    # a failed pass is retried on the resync, and then stays visibly failed
    MAX_ATTEMPTS = 3

    def latest(self, entity_kind: str, entity_id: str) -> JobState | None:
        """The most recent job for one entity."""
        return self.projection.latest(entity_kind, entity_id)

    def running(self) -> tuple[JobState, ...]:
        """Every job still running — a restart's demotion input."""
        return self.projection.running()

    def latest_for_batch(self, batch_id: str) -> tuple[JobState, ...]:
        """The latest job for every page of one batch."""
        return self.projection.latest_for_batch(batch_id)

    def alive(self, entity_kind: str, entity_id: str, *, now: str | None = None) -> bool:
        """Whether a live lease holds the entity — the killed-pass rule."""
        current = self.latest(entity_kind, entity_id)
        return current is not None and current.is_live(now or _now())

    def claim(self, request: JobClaim) -> JobState | None:
        """Take the entity's work, or return None when a live pass holds it.

        A pending row, an expired running row and a retryable failed row are
        claimed in place (the attempt counter rises); a completed row starts
        the next piece of work as a new job."""
        at = request.now or _now()
        current = self.latest(request.entity_kind, request.entity_id)
        if current is not None and current.is_live(at):
            return None
        if current is not None and current.status in ("pending", "running"):
            return self._transition(
                replace(
                    current,
                    status="running",
                    attempts=current.attempts + 1,
                    lease_owner=request.owner,
                    lease_until=_expiry(at, request.ttl_seconds),
                    last_error="",
                    updated_at=at,
                ),
                "started",
            )
        if current is not None and current.status == "failed":
            if current.attempts >= self.MAX_ATTEMPTS:
                return None
            return self._transition(
                replace(
                    current,
                    status="running",
                    attempts=current.attempts + 1,
                    lease_owner=request.owner,
                    lease_until=_expiry(at, request.ttl_seconds),
                    last_error="",
                    updated_at=at,
                ),
                "retried",
            )
        return self.start(request)

    def start(self, request: JobClaim) -> JobState:
        """Open one running job for an entity — one change."""
        at = request.now or _now()
        job = JobState(
            job_id=uuid4().hex,
            kind=request.kind,
            entity_kind=request.entity_kind,
            entity_id=request.entity_id,
            status="running",
            attempts=1,
            lease_owner=request.owner,
            lease_until=_expiry(at, request.ttl_seconds),
            updated_at=at,
        )
        return self._transition(job, "started")

    def finish(self, job_id: str, *, owner: str) -> JobState:
        """Close one running job as done — one change.

        A stale owner's completion raises `LeaseLost`: the work was taken over
        by a newer lease, so its result belongs to the old attempt."""
        return self._close(job_id, status="done", event_type="finished", error="", owner=owner)

    def fail(self, job_id: str, error: str, *, owner: str) -> JobState:
        """Close one running job as failed — one change."""
        return self._close(job_id, status="failed", event_type="failed", error=error, owner=owner)

    def renew(
        self,
        job_id: str,
        *,
        owner: str,
        ttl_seconds: int = JobState.DEFAULT_LEASE_SECONDS,
        now: str | None = None,
    ) -> JobState:
        """Extend the live pass's lease; a stale owner raises `LeaseLost`."""
        current = self.get(job_id)
        if current is None:
            raise NotFound(f"no job {job_id}")
        if current.status != "running" or current.lease_owner != owner:
            raise LeaseLost(job_id, owner)
        at = now or _now()
        return self._transition(
            replace(current, lease_until=_expiry(at, ttl_seconds), updated_at=at),
            "renewed",
        )

    def expire(self, *, kind: str = "reconcile", now: str | None = None) -> tuple[str, ...]:
        """Return a killed pass's job to pending — the restart rule.

        A running job whose lease has passed is not running any more; the next
        resync claims it as the next attempt."""
        at = now or _now()
        expired: list[str] = []
        for job in self.running():
            if job.kind != kind or job.is_live(at):
                continue
            _ = self._transition(
                replace(job, status="pending", lease_owner="", lease_until="", updated_at=at),
                "expired",
            )
            expired.append(job.job_id)
        return tuple(expired)

    def _close(self, job_id: str, *, status: JobStatus, event_type: str, error: str, owner: str) -> JobState:
        """Close a running job; a job already closed is a no-op, so a duplicate
        completion cannot write a second change. A caller whose owner differs
        from the stored lease owner raises `LeaseLost`."""
        current = self.get(job_id)
        if current is None:
            raise NotFound(f"no job {job_id}")
        if current.status in ("done", "failed"):
            return current
        if current.lease_owner != owner:
            # the restart demotion names the dead pass's own owner; a legacy
            # ownerless row is closed by the demotion naming its empty owner too
            raise LeaseLost(job_id, owner)
        return self._transition(
            replace(
                current,
                status=status,
                lease_owner="",
                lease_until="",
                last_error=error,
                updated_at=_now(),
            ),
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
