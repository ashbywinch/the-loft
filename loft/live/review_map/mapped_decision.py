"""MappedDecision."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.review_map.mapped_basis import MappedBasis


@dataclass(frozen=True)
class MappedDecision:
    """The live decision and basis an old review decision maps to."""

    decision: str
    basis: MappedBasis | None
