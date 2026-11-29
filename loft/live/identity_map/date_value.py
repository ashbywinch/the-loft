"""date_value."""

from __future__ import annotations

from document.date_value import DateValue


def date_value(date: str, precision: str, date2: str | None = None, *, phrase: str | None = None) -> DateValue:
    """The structured DateValue for an old date/precision pair."""
    qualifier = {"approx": "about", "estimated": "estimated"}.get(precision)
    kind = "date"
    span: str | None = None
    start = _stated_parts(date, precision) if date else None
    end = _parts(date2) if date2 else None
    if precision in ("before", "after", "between"):
        kind, span = "range", precision
        if precision == "before":
            start, end = None, _parts(date)
        elif precision == "after":
            start, end = _parts(date), None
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


def _parts(date: str) -> dict[str, int]:
    """The year/month/day parts of an ISO date, as far as it goes."""
    text = str(date).strip()
    parts: dict[str, int] = {}
    if len(text) >= 4 and text[:4].isdigit():
        parts["year"] = int(text[:4])
    if len(text) >= 7 and text[5:7].isdigit() and text[4] == "-":
        parts["month"] = int(text[5:7])
    if len(text) >= 10 and text[8:10].isdigit() and text[7] == "-":
        parts["day"] = int(text[8:10])
    return parts


def _stated_parts(date: str, precision: str) -> dict[str, int]:
    """The parts the precision actually states (a year keeps no month/day)."""
    parts = _parts(date)
    if precision == "year":
        return {"year": parts["year"]} if "year" in parts else {}
    if precision == "month":
        return {key: parts[key] for key in ("year", "month") if key in parts}
    return parts
