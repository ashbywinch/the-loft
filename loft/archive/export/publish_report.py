"""One publish's outcome: the release id and object counts."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PublishReport:
    """What one read-model publish wrote, reused and removed."""

    release: str
    uploaded: int
    reused: int
    deleted: int
    media_uploaded: int = 0
    media_reused: int = 0
    media_bytes: int = 0
