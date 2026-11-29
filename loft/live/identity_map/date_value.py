"""date_value."""

from __future__ import annotations

from document.date_value import DateValue
from loft.live.identity_map.date_parts import date_parts
from loft.live.identity_map.stated_date_parts import stated_date_parts


def date_value(date: str, precision: str, date2: str | None = None, *, phrase: str | None = None) -> DateValue:
    """The structured DateValue for an old date/precision pair."""
    qualifier = {"approx": "about", "estimated": "estimated"}.get(precision)
    kind = "date"
    span: str | None = None
    start = stated_date_parts(date, precision) if date else None
    end = date_parts(date2) if date2 else None
    if precision in ("before", "after", "between"):
        kind, span = "range", precision
        if precision == "before":
            start, end = None, date_parts(date)
        elif precision == "after":
            start, end = date_parts(date), None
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
