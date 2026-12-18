"""The display form of a DateValue — the one `date_text` the archive and the
app read."""

from __future__ import annotations

from loft.document.date_value import DateValue


def date_text(value: DateValue | None) -> str:
    """The display form of a DateValue — '14 May 1963', 'about 1963',
    'between 1880 and 1881', 'from 1960 to 1970', or the phrase when one was
    stated. A non-Gregorian calendar names itself beside the date."""
    if value is None:
        return ""
    if value.phrase:
        return value.phrase
    if value.range_:
        text = _range_text(value)
    elif value.type == "period":
        text = _period_text(value)
    else:
        text = _point_text(value)
    if value.calendar and value.calendar != "gregorian" and text:
        text = f"{text} ({value.calendar})"
    return text


def _range_text(value: DateValue) -> str:
    if value.range_ == "before":
        return f"before {_parts_text(value.to)}"
    if value.range_ == "after":
        return f"after {_parts_text(value.from_)}"
    return f"between {_parts_text(value.from_)} and {_parts_text(value.to)}"


def _period_text(value: DateValue) -> str:
    if value.from_ and value.to:
        return f"from {_parts_text(value.from_)} to {_parts_text(value.to)}"
    if value.from_:
        return f"from {_parts_text(value.from_)}"
    if value.to:
        return f"to {_parts_text(value.to)}"
    return ""


def _point_text(value: DateValue) -> str:
    text = _parts_text(value.from_)
    if value.qualifier == "about":
        return f"about {text}"
    if value.qualifier in ("estimated", "calculated"):
        return f"{text} ({value.qualifier})"
    return text


def _parts_text(parts: dict[str, int] | None) -> str:
    if not parts:
        return ""
    year = parts.get("year", "")
    month = parts.get("month")
    day = parts.get("day")
    if day and month:
        return f"{day} {DateValue.MONTHS[month - 1]} {year}"
    if month:
        return f"{DateValue.MONTHS[month - 1]} {year}"
    return str(year)
