"""ReviewRows."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.review_row.review_decision_row import ReviewDecisionRow
from loft.live.review_row.review_message_row import ReviewMessageRow
from loft.live.review_row.review_session_row import ReviewSessionRow


@dataclass(frozen=True)
class ReviewRows:
    """One session's projection rows — the session and its two ordinal lists."""

    session: ReviewSessionRow
    messages: tuple[ReviewMessageRow, ...]
    decisions: tuple[ReviewDecisionRow, ...]
