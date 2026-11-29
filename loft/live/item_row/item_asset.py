"""ItemAsset."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ItemAsset:
    """One item → asset edge: the kind, the file name, the caption, the order."""

    asset_id: str
    kind: str
    file: str
    caption: str
    ordinal: int
