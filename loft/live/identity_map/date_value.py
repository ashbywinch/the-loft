"""date_value."""

from __future__ import annotations

from loft.document.date_value import DateValue


def date_value(date: str, precision: str, date2: str | None = None, *, phrase: str | None = None) -> DateValue:
    """The structured DateValue for an old date/precision pair."""
    return DateValue.from_legacy(date, precision, date2, phrase=phrase)
