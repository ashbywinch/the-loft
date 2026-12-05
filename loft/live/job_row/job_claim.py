"""JobClaim — one request to take or open a job, with its lease terms."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.job_row.job_state import JobState


@dataclass(frozen=True)
class JobClaim:
    """What a caller asks the queue for: the entity, the owner and the terms."""

    kind: str
    entity_kind: str
    entity_id: str
    owner: str = ""
    ttl_seconds: int = JobState.DEFAULT_LEASE_SECONDS
    now: str | None = None
