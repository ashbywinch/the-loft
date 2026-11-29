"""renders_estimated."""

from __future__ import annotations


def renders_estimated(basis: dict[str, str] | None) -> bool:
    """Is this basis rendered as the old ``estimated`` status? A confirmed
    record whose basis is recollection/inference below certainty is
    (TECHSPEC/05 §18.2)."""
    return bool(basis) and basis.get("basis") in ("recollection", "inference") and basis.get("confidence") != "certain"
