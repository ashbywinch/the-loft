"""date_value."""

from __future__ import annotations

from datetime import datetime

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
    """The year/month/day parts of an ISO date, as far as it goes — parsed by the
    standard library, never by slicing, so a date it refuses ("1963-13",
    "1963-02-30") yields no parts instead of a plausible-looking number. A form
    outside the vocabulary yields none: the date's own words belong in the
    phrase, not in a guessed number."""
    text = str(date).strip()
    # the forms the vocabulary states, longest first, each with the parts it
    # states: the datetime's own attribute names, so a new form carries its parts
    forms = (
        ("%Y-%m-%d", ("year", "month", "day")),
        ("%Y-%m", ("year", "month")),
        ("%Y", ("year",)),
    )
    for form, keys in forms:
        try:
            parsed = datetime.strptime(text, form)
        except ValueError:
            continue
        return {key: getattr(parsed, key) for key in keys}
    return {}


def _stated_parts(date: str, precision: str) -> dict[str, int]:
    """The parts the precision actually states (a year keeps no month/day)."""
    parts = _parts(date)
    if precision == "year":
        return {"year": parts["year"]} if "year" in parts else {}
    if precision == "month":
        return {key: parts[key] for key in ("year", "month") if key in parts}
    return parts
