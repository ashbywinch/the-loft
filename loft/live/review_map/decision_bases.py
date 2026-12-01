"""DecisionBases."""

from __future__ import annotations

from loft.live.review_map.mapped_basis import MappedBasis


class DecisionBases:
    """The two basis/confidence pairs the migration assigns."""

    KNOWN: MappedBasis = MappedBasis(basis="knowledge", confidence="certain")
    RECOLLECTED: MappedBasis = MappedBasis(basis="recollection", confidence="possible")
