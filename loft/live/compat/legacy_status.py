"""legacy_status."""

from __future__ import annotations

from loft.live.identity_map import renders_estimated


def legacy_status(status: str, basis: dict[str, str] | None) -> str:
    """The old status for a live disposition + basis (`estimated` is the
    rendering of a confirmed recollection below certainty)."""
    if status in ("proposed", "estimated", "rejected"):
        return status
    if renders_estimated(basis):
        return "estimated"
    return "confirmed"
