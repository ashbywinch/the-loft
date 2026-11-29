"""stated_date_parts."""

from __future__ import annotations

from loft.live.identity_map.date_parts import date_parts


def stated_date_parts(date: str, precision: str) -> dict[str, int]:
    """The parts the precision actually states (a year keeps no month/day)."""
    parts = date_parts(date)
    if precision == "year":
        return {"year": parts["year"]} if "year" in parts else {}
    if precision == "month":
        return {key: parts[key] for key in ("year", "month") if key in parts}
    return parts
