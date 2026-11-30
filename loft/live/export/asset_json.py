"""AssetJson."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AssetJson:
    """One asset reference in an item's publication: the catalog entry and,
    for a page, the batch it was scanned in."""

    kind: str
    file: str
    sha256: str
    caption: str = ""
    path: str | None = None
    batch: str | None = None

    def to_dict(self) -> dict[str, object]:
        data: dict[str, object] = {
            "kind": self.kind,
            "file": self.file,
            "sha256": self.sha256,
            "caption": self.caption,
        }
        if self.path is not None:
            data["path"] = self.path
        if self.batch is not None:
            data["batch"] = self.batch
        return data
