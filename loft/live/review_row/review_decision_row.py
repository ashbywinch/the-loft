"""ReviewDecisionRow."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ReviewDecisionRow:
    """One reviewer determination, in the session's ordinal sequence."""

    session_id: str
    ordinal: int
    subject_kind: str
    subject_id: str | None
    decision: str
    basis: dict[str, Any] | None
    actor_person_id: str
    at: str
    event_seq: int = 0
