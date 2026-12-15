"""The review surface's page-state wire records — one class per module."""

from __future__ import annotations

from pipeline.api.page_review_state.document_review_state import DocumentReviewState
from pipeline.api.page_review_state.link_placement import LinkPlacement
from pipeline.api.page_review_state.links_request import LinksRequest
from pipeline.api.page_review_state.page_review_state_answer import PageReviewStateAnswer
from pipeline.api.page_review_state.review_target import ReviewTarget
from pipeline.api.page_review_state.ticks_request import TicksRequest

__all__ = [
    "DocumentReviewState",
    "LinkPlacement",
    "LinksRequest",
    "PageReviewStateAnswer",
    "ReviewTarget",
    "TicksRequest",
]
