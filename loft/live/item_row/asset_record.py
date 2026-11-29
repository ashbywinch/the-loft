"""AssetRecord."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AssetRecord:
    """One file in the asset catalog — bytes stay on disk, the row names them."""

    asset_id: str
    sha256: str
    kind: str
    mime: str
    size: int
    path: str
    derivative_of: str | None = None
    event_seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        """The catalog entry as the event payload's reference."""
        out: dict[str, Any] = {
            "asset_id": self.asset_id,
            "sha256": self.sha256,
            "kind": self.kind,
            "mime": self.mime,
            "size": self.size,
            "path": self.path,
        }
        if self.derivative_of is not None:
            out["derivative_of"] = self.derivative_of
        return out

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> AssetRecord:
        return cls(
            asset_id=str(raw["asset_id"]),
            sha256=str(raw["sha256"]),
            kind=str(raw["kind"]),
            mime=str(raw["mime"]),
            size=int(raw["size"]),
            path=str(raw["path"]),
            derivative_of=raw.get("derivative_of"),
        )
