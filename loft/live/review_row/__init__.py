"""The review-session projection — the session, its messages and its decisions.

TECHSPEC/05 §18.4: `review_sessions` is the conversation's state,
`review_messages` the transcript and `review_decisions` the outcomes. The old
session's attempts flatten into one ordinal sequence each; the decisions map
to the target vocabulary (`review_map`), and the assistant's reasoning is a
content-addressed blob referenced by `thinking_sha`."""

from __future__ import annotations

from loft.live.review_row.review_decision_row import ReviewDecisionRow
from loft.live.review_row.review_message_row import ReviewMessageRow
from loft.live.review_row.review_projection import ReviewProjection
from loft.live.review_row.review_row import ReviewRow
from loft.live.review_row.review_rows import ReviewRows
from loft.live.review_row.review_session_row import ReviewSessionRow
from loft.live.review_row.session_from_payload import session_from_payload
from loft.live.review_row.session_payload import SessionPayload
from loft.live.review_row.session_wire import SessionWire
from loft.live.review_row.session_with_thinking import session_with_thinking

__all__ = [
    "ReviewDecisionRow",
    "ReviewMessageRow",
    "ReviewProjection",
    "ReviewRow",
    "ReviewRows",
    "ReviewSessionRow",
    "session_from_payload",
    "SessionPayload",
    "SessionWire",
    "session_with_thinking",
]
