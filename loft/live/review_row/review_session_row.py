"""ReviewSessionRow."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ReviewSessionRow:
    """One review session's current state."""

    session_id: str
    kind: str
    subject_kind: str
    subject_id: str | None
    actor_person_id: str
    status: str
    current_attempt: int | None
    closed_at: str | None
    version: int = 0
