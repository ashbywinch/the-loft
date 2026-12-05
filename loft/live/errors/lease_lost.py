"""LeaseLost — the caller no longer holds the job it is trying to write."""

from __future__ import annotations

from loft.live.errors.conflict import Conflict


class LeaseLost(Conflict):
    """Another pass took the job's lease over; this caller's write is refused.

    A job operation that finds the lease under a different owner raises this
    rather than returning None, so every caller cannot mistake "I no longer
    own this work" for a value it may ignore."""

    def __init__(self, job_id: str, owner: str) -> None:
        super().__init__(f"job {job_id} is leased by another pass (was {owner})")
        self.job_id: str = job_id
        self.owner: str = owner
