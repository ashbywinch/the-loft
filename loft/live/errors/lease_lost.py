"""LeaseLost — the caller no longer holds the job it is trying to write."""

from __future__ import annotations

from loft.live.errors.conflict import Conflict


class LeaseLost(Conflict):
    """The caller no longer holds the job — another pass took it, or it closed.

    A job operation that cannot act under the caller's lease raises this rather
    than returning None, so no caller can mistake "I no longer own this work"
    for a value it may ignore."""

    def __init__(self, job_id: str, owner: str) -> None:
        super().__init__(f"job {job_id} is no longer leased by {owner}")
        self.job_id: str = job_id
        self.owner: str = owner
