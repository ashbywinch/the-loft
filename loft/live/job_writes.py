"""The worker's pass leases (C2).

A machine pass claims a `reconcile` job for its batch before it runs and closes
it with its owner when it ends. The lease is the liveness fact: a pass that
dies stops renewing, the lease expires, and the next resync returns the job to
`pending` — the killed pass's work, not a pid stamp's guess.
"""

from __future__ import annotations

from datetime import UTC, datetime

from loft.live.job_row import JobClaim, JobState
from loft.live.protocols import BatchStore


class JobWrites:
    """The pass jobs: claim with a lease, close with the owner."""

    def __init__(self, store: BatchStore) -> None:
        self.store: BatchStore = store

    def begin(
        self,
        batch_id: str,
        *,
        owner: str,
        ttl_seconds: int = JobState.DEFAULT_LEASE_SECONDS,
        now: str | None = None,
    ) -> JobState | None:
        """Claim the batch's pass, or None when a live pass (or the attempt
        limit) holds it."""
        with self.store.change(actor="pipeline", note=f"begin pass {batch_id}") as change:
            return change.jobs.claim(
                JobClaim(
                    kind="reconcile",
                    entity_kind="batch",
                    entity_id=batch_id,
                    owner=owner,
                    ttl_seconds=ttl_seconds,
                    now=now,
                )
            )

    def renew(
        self,
        job_id: str,
        *,
        owner: str,
        ttl_seconds: int = JobState.DEFAULT_LEASE_SECONDS,
        now: str | None = None,
    ) -> JobState | None:
        with self.store.change(actor="pipeline", note=f"renew pass {job_id}") as change:
            return change.jobs.renew(job_id, owner=owner, ttl_seconds=ttl_seconds, now=now)

    def finish(self, job_id: str, *, owner: str) -> JobState | None:
        with self.store.change(actor="pipeline", note=f"finish pass {job_id}") as change:
            return change.jobs.finish(job_id, owner=owner)

    def fail(self, job_id: str, *, owner: str, error: str) -> JobState | None:
        with self.store.change(actor="pipeline", note=f"fail pass {job_id}") as change:
            return change.jobs.fail(job_id, error, owner=owner)

    def expire(self, *, now: str | None = None) -> tuple[str, ...]:
        """Return every dead pass's job to pending — the resync's restart step."""
        at = now or datetime.now(UTC).isoformat()
        if not any(job.kind == "reconcile" and not job.is_live(at) for job in self.store.jobs.running()):
            return ()
        with self.store.change(actor="pipeline", note="expire pass leases") as change:
            return change.jobs.expire(now=now)

    def alive(self, batch_id: str, *, now: str | None = None) -> bool:
        return self.store.jobs.alive("batch", batch_id, now=now)
