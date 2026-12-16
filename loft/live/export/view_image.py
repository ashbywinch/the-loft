"""One rendered view image ready for the global `media/<sha>` store."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ViewImage:
    """The derivative bytes and the source they belong to."""

    kind: str
    key: str
    sha256: str
    content_type: str
    body: bytes
