"""ManifestAsset."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ManifestAsset:
    """One asset in the manifest: the scan area's path, its hash and kind."""

    path: str
    sha256: str
    kind: str

    def to_dict(self) -> dict[str, str]:
        return {"path": self.path, "sha256": self.sha256, "kind": self.kind}
