"""The review state the drafts payload carries for one document."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DocumentReviewState:
    """The signed-in reviewer's ticks and the page's insertion links, per
    page."""

    ticks: dict[str, dict[str, str]]
    links: dict[str, list[dict[str, Any]]]

    def to_dict(self) -> dict[str, Any]:
        return {"ticks": self.ticks, "links": self.links}
