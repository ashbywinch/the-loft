"""The page a review-state request names, and the reviewer writing it."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ReviewTarget:
    """The page a review-state request names, and the reviewer writing it."""

    page_id: str
    reviewer: str
