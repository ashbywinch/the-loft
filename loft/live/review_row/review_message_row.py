"""ReviewMessageRow."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ReviewMessageRow:
    """One transcript line, in the session's ordinal sequence."""

    session_id: str
    ordinal: int
    role: str
    actor_person_id: str | None
    text: str
    thinking_sha: str | None
    at: str
    event_seq: int = 0
