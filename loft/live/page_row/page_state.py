"""PageState."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PageState:
    """One page's current state — the image, orientation, category and stage."""

    page_id: str
    image_asset_id: str
    sha256: str
    revision: int
    rotation: int
    category: str
    status: str
    event_seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_id": self.page_id,
            "image_asset_id": self.image_asset_id,
            "sha256": self.sha256,
            "revision": self.revision,
            "rotation": self.rotation,
            "category": self.category,
            "status": self.status,
        }
