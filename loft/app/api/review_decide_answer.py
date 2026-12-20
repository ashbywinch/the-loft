"""The /api/review/decide answer for a recorded decision.

The person's record after the decision (None when a duplicate delete found
them already gone), the confirmation words the family saw — rendered, shown
verbatim and recorded verbatim — and the accurate remaining count: the
client's projection is stale until reload, so the count comes from the
server's post-decision truth.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.pipeline.review.investigation import confirmation_message

__all__ = ["ReviewDecideAnswer", "confirmation_message"]


@dataclass(frozen=True)
class ReviewDecideAnswer:
    """The decide route's answer: the decided person and the walk's state."""

    person: dict[str, Any] | None
    message: str
    pending: int
    ok: bool = True
