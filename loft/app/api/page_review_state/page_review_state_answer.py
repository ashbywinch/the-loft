"""The review-state route's answer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PageReviewStateAnswer:
    """The review-state route's answer."""

    batch_id: str
    page: str
    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "batch_id": self.batch_id, "page": self.page}
