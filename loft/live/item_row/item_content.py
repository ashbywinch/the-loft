"""ItemContent."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ItemContent:
    """One item's current content kind, its sha, and whether it is trusted."""

    kind: str
    sha256: str
    trust: str

    def to_dict(self) -> dict[str, str]:
        return {"sha256": self.sha256, "trust": self.trust}

    @classmethod
    def from_dict(cls, kind: str, raw: dict[str, str]) -> ItemContent:
        return cls(kind=kind, sha256=str(raw["sha256"]), trust=str(raw["trust"]))
