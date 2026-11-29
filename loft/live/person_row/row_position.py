"""RowPosition."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RowPosition:
    """Where a projection row stands in the log — the shared columns."""

    version: int
    event_no: int
    event_seq: int
    updated_at: str
