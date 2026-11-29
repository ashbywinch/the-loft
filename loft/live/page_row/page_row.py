"""PageRow."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PageRow:
    """One queryable row — the reading line as the review renders it."""

    page_id: str
    ordinal: int
    source: str
    trust: str
    text: str
    box: str
    kind: str
    orientation: int
    revision: int
    event_seq: int = 0
