"""JobState — one machine-work row: what is queued, running, done or failed.

The jobs table is operational (TECHSPEC/05 §18: rebuilt from `job/*`, not
truth). A page's re-read request opens one row; its completion or failure
closes it. The row is the live record the exporter turns back into the old
`.jobs.json` the review surface polls.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, cast

JobStatus = Literal["pending", "running", "done", "failed"]

JOB_STATUSES = frozenset({"pending", "running", "done", "failed"})


@dataclass(frozen=True)
class JobState:
    """One job's state — its page, its kind and how far it has got."""

    job_id: str
    kind: str
    entity_kind: str
    entity_id: str
    status: JobStatus
    attempts: int = 0
    lease_owner: str = ""
    lease_until: str = ""
    last_error: str = ""
    updated_at: str = ""
    event_seq: int = 0

    def __post_init__(self) -> None:
        if not self.job_id.strip():
            raise ValueError("a job needs an id")
        if self.status not in JOB_STATUSES:
            raise ValueError(f"unknown job status: {self.status!r}")

    def to_dict(self) -> dict[str, Any]:
        """The job as its event payload / projection row (the seq is the
        projection's, not the payload's)."""
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "entity_kind": self.entity_kind,
            "entity_id": self.entity_id,
            "status": self.status,
            "attempts": self.attempts,
            "lease_owner": self.lease_owner,
            "lease_until": self.lease_until,
            "last_error": self.last_error,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> JobState:
        """The job a payload or projection row states."""
        status = str(raw.get("status", ""))
        if status not in JOB_STATUSES:
            raise ValueError(f"unknown job status: {status!r}")
        return cls(
            job_id=str(raw.get("job_id", "")),
            kind=str(raw.get("kind", "")),
            entity_kind=str(raw.get("entity_kind", "")),
            entity_id=str(raw.get("entity_id", "")),
            status=cast(JobStatus, status),
            attempts=int(raw.get("attempts") or 0),
            lease_owner=str(raw.get("lease_owner") or ""),
            lease_until=str(raw.get("lease_until") or ""),
            last_error=str(raw.get("last_error") or ""),
            updated_at=str(raw.get("updated_at") or ""),
            event_seq=int(raw.get("event_seq") or 0),
        )
