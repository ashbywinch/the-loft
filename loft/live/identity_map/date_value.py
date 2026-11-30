"""date_value."""

from __future__ import annotations

from document.date_value import DateValue
from tools.gedcom_date import GedcomDate


def date_value(date: str, precision: str, date2: str | None = None, *, phrase: str | None = None) -> DateValue:
    """The structured DateValue for an old date/precision pair."""
    qualifier = {"approx": "about", "estimated": "estimated"}.get(precision)
    kind = "date"
    span: str | None = None
    start = _stated_parts(date, precision) if date else None
    end = GedcomDate.parts(date2) if date2 else None
    if precision in ("before", "after", "between"):
        kind, span = "range", precision
        if precision == "before":
            start, end = None, GedcomDate.parts(date)
        elif precision == "after":
            start, end = GedcomDate.parts(date), None
    elif precision == "period":
        kind = "period"
    return DateValue(
        calendar="gregorian",
        type=kind,
        qualifier=qualifier,
        range_=span,
        from_=start,
        to=end,
        phrase=phrase,
    )


def _stated_parts(date: str, precision: str) -> dict[str, int]:
    """The parts the precision actually states (a year keeps no month/day)."""
    parts = GedcomDate.parts(date)
    if precision == "year":
        return {"year": parts["year"]} if "year" in parts else {}
    if precision == "month":
        return {key: parts[key] for key in ("year", "month") if key in parts}
    return parts
