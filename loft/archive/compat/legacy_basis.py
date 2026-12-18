"""legacy_basis."""

from __future__ import annotations

from loft.live.identity_map import BasisKinds


def legacy_basis(basis: dict[str, str] | None) -> dict[str, str] | None:
    """The old wire basis — the reviewer's own words, never the model's
    basis/confidence pair."""
    evidence = {key: str(value) for key, value in (basis or {}).items() if key in BasisKinds.EVIDENCE and value}
    return evidence or None
