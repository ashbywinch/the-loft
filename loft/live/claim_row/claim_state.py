"""ClaimState — one thing the review queue is waiting on.

TECHSPEC/05 §18.7: the review queue is a view over `claims`. A claim is one
thing a reviewer must resolve — an import, a document, an unfinished memory or
a failed integrity check — with the origin it came from, the subject it points
at, the walk's phase and whether it is still open.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar


@dataclass(frozen=True)
class ClaimState:
    """One review-queue claim."""

    # what raised the claim: the review hub's queues
    ORIGIN_KINDS: ClassVar[tuple[str, ...]] = ("import", "document", "memory", "integrity")
    # the claim walk's phases (tools/claims/claim.py) plus the queue's close
    PHASES: ClassVar[tuple[str, ...]] = ("identity", "disposition", "population", "closed")
    # the queue's own state; a reopen resolves one claim and opens a new one
    STATES: ClassVar[tuple[str, ...]] = ("open", "resolved")

    claim_id: str
    origin_kind: str
    origin_id: str
    subject_kind: str
    subject_id: str
    phase: str
    state: str
    evidence_sha: str
    event_seq: int = 0

    def __post_init__(self) -> None:
        if not self.claim_id.strip():
            raise ValueError("a claim needs an id")
        if self.origin_kind not in ClaimState.ORIGIN_KINDS:
            raise ValueError(f"unknown claim origin: {self.origin_kind!r}")
        if not self.origin_id.strip():
            raise ValueError("a claim needs an origin id")
        if self.phase not in ClaimState.PHASES:
            raise ValueError(f"unknown claim phase: {self.phase!r}")
        if self.state not in ClaimState.STATES:
            raise ValueError(f"unknown claim state: {self.state!r}")

    @property
    def is_open(self) -> bool:
        return self.state == "open"

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "origin_kind": self.origin_kind,
            "origin_id": self.origin_id,
            "subject_kind": self.subject_kind,
            "subject_id": self.subject_id,
            "phase": self.phase,
            "state": self.state,
            "evidence_sha": self.evidence_sha,
        }
