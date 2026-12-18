"""session_with_thinking."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from loft.live.review_row.review_row import ReviewRow
from loft.records.records import Session


def session_with_thinking(session: Session, thinking: dict[str, str], content: Any) -> Session:
    """The session as the archive's API returns it: the message's thinking
    text restored from its content sha (the payload carries only the shas)."""
    attempts = []
    for attempt_index, attempt in enumerate(session.attempts):
        messages = []
        for message_index, message in enumerate(attempt.messages):
            sha = thinking.get(ReviewRow.thinking_key(attempt_index, message_index))
            if sha is None:
                messages.append(message)
            else:
                messages.append(replace(message, thinking=content.get(sha).decode("utf-8")))
        attempts.append(replace(attempt, messages=tuple(messages)))
    return replace(session, attempts=tuple(attempts))
