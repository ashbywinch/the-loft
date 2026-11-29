"""MappedDecision."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MappedDecision:
    """The live decision and basis an old review decision maps to."""

    decision: str
    basis: dict[str, Any] | None
