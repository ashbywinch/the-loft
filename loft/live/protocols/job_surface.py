"""JobSurface — the worker's pass leases (C2).

The concrete implementation is `loft.live.job_writes.JobWrites`; the worker and
the reconciler are typed against this contract so a test can hand them a
recording surface with no database (TECHSPEC/08 §19.7)."""

from __future__ import annotations

from typing import Protocol

from loft.live.job_row import JobState


class JobSurface(Protocol):
    """One machine pass's lease: claim, renew, close, expire, ask.

    A renew or close whose job is no longer the caller's raises
    `loft.live.errors.LeaseLost` — never returns a value a caller can ignore."""

    def begin(
        self,
        batch_id: str,
        *,
        owner: str,
        ttl_seconds: int = JobState.DEFAULT_LEASE_SECONDS,
        now: str | None = None,
    ) -> JobState | None: ...

    def renew(
        self,
        job_id: str,
        *,
        owner: str,
        ttl_seconds: int = JobState.DEFAULT_LEASE_SECONDS,
        now: str | None = None,
    ) -> JobState: ...

    def finish(self, job_id: str, *, owner: str) -> JobState: ...

    def fail(self, job_id: str, *, owner: str, error: str) -> JobState: ...

    def expire(self, *, now: str | None = None) -> tuple[str, ...]: ...

    def alive(self, batch_id: str, *, now: str | None = None) -> bool: ...
