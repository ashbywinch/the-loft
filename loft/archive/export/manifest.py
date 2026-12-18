"""Manifest."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.archive.export.counts import Counts
from loft.archive.export.manifest_asset import ManifestAsset
from loft.archive.export.manifest_page import ManifestPage


@dataclass(frozen=True)
class Manifest:
    """The human archive's manifest: the schema, the exported event point,
    the content identity, the counts, and every page and asset the document
    leg references."""

    schema: int
    exported_through: int
    exported_at: str
    content_id: str
    counts: Counts
    pages: tuple[ManifestPage, ...]
    assets: tuple[ManifestAsset, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "exported_through": self.exported_through,
            "exported_at": self.exported_at,
            "content_id": self.content_id,
            "counts": self.counts.to_dict(),
            "pages": [page.to_dict() for page in self.pages],
            "assets": [asset.to_dict() for asset in self.assets],
        }
