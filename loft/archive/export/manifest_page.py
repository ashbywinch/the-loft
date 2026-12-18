"""ManifestPage."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ManifestPage:
    """One scan page in the manifest: its batch, page name, path and hash."""

    batch: str
    page: str
    path: str
    sha256: str

    def to_dict(self) -> dict[str, str]:
        return {"batch": self.batch, "page": self.page, "path": self.path, "sha256": self.sha256}
