"""The review surface's page-state wire records — one class per module."""

from __future__ import annotations

from loft.app.api.page_review_state.document_review_state import DocumentReviewState
from loft.app.api.page_review_state.link_placement import LinkPlacement
from loft.app.api.page_review_state.links_request import LinksRequest
from loft.app.api.page_review_state.page_review_state_answer import PageReviewStateAnswer
from loft.app.api.page_review_state.review_target import ReviewTarget
from loft.app.api.page_review_state.ticks_request import TicksRequest

__all__ = [
    "DocumentReviewState",
    "LinkPlacement",
    "LinksRequest",
    "PageReviewStateAnswer",
    "ReviewTarget",
    "TicksRequest",
]
