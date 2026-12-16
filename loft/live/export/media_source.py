"""One page or item image the read-model publisher turns into a view image."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MediaSource:
    """A source image whose derivative is a published `media/<sha>` object."""

    kind: str
    key: str
    source: str
    mime: str

    def __post_init__(self) -> None:
        if self.kind not in ("page", "asset"):
            raise ValueError(f"unknown media source kind: {self.kind!r}")
        if not self.key.strip() or not self.source.strip():
            raise ValueError("a media source needs a key and a source path")
