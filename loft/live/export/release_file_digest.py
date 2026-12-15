"""One file digest in a read-model release manifest."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ReleaseFileDigest:
    """The path, sha256 and size of one release file."""

    path: str
    sha256: str
    size: int

    @classmethod
    def of(cls, path: str, body: bytes) -> ReleaseFileDigest:
        return cls(path=path, sha256=hashlib.sha256(body).hexdigest(), size=len(body))

    def to_dict(self) -> dict[str, Any]:
        return {"sha256": self.sha256, "size": self.size}
