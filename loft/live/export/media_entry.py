"""One entry in the published `media.json` map."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MediaEntry:
    """A view image's wire entry: its sha, content type and byte size."""

    sha256: str
    content_type: str
    size: int

    def to_dict(self) -> dict[str, Any]:
        return {"sha256": self.sha256, "content_type": self.content_type, "size": self.size}
