"""One GEDCOM date: the DateValue, its GEDCOM 7 payload, and back.

The adapter maps both directions: ``from_payload`` reads a GEDCOM 7 DATE
payload — exact, year, month, about/estimated/calculated, before/after/between,
period, phrase and calendar — into the archive's ``DateValue``; ``payload``
renders any ``DateValue`` back to the payload that states it. ``from_dict`` /
``to_dict`` keep the island's wire: the old ``{date, precision, date2}`` shape
for the forms it can state, and ``date_json`` + ``date_text`` for the richer
forms.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, ClassVar

from loft.document.date_text import date_text
from loft.document.date_value import DateValue
from loft.records.dated_fact import DatedFact

_QUALIFIER = re.compile(r"^(ABT|EST|CAL|BEF|AFT)\s+(.+)$")
_BETWEEN = re.compile(r"^BET\s+(.+)\s+AND\s+(.+)$")
PERIOD_RE = re.compile(r"^FROM\s+(.+)\s+TO\s+(.+)$")
_FROM_ONLY = re.compile(r"^FROM\s+(.+)$")
_TO_ONLY = re.compile(r"^TO\s+(.+)$")
_INTERPRETED = re.compile(r"^INT\s+(.+?)\s*\((.+)\)$")
_CALENDAR = re.compile(r"^@#D([A-Z]+)@\s*(.+)$")


def _iso(value: str) -> str:
    """'7 JAN 1871' -> '1871-01-07'; 'JAN 1871' -> '1871-01'; '1871' stays."""
    value = value.strip()
    parts = value.split()
    if len(parts) == 3 and parts[1].upper() in GedcomDate.MONTH_NUMBERS:
        return f"{parts[2]}-{GedcomDate.MONTH_NUMBERS[parts[1].upper()]:02d}-{int(parts[0]):02d}"
    if len(parts) == 2 and parts[0].upper() in GedcomDate.MONTH_NUMBERS:
        return f"{parts[1]}-{GedcomDate.MONTH_NUMBERS[parts[0].upper()]:02d}"
    return value


def _parts(text: str) -> dict[str, int]:
    parts = DateValue.parts(_iso(text))
    return parts if parts else {}


def _date_payload(parts: dict[str, int] | None) -> str:
    if not parts or "year" not in parts:
        return ""
    if "day" in parts and "month" in parts:
        return f"{parts['day']} {GedcomDate.MONTHS[int(parts['month']) - 1]} {parts['year']}"
    if "month" in parts:
        return f"{GedcomDate.MONTHS[int(parts['month']) - 1]} {parts['year']}"
    return str(parts["year"])


@dataclass(frozen=True)
class GedcomDate:
    """A GEDCOM date carrying the structured DateValue it states."""

    MONTHS: ClassVar[tuple[str, ...]] = (
        "JAN",
        "FEB",
        "MAR",
        "APR",
        "MAY",
        "JUN",
        "JUL",
        "AUG",
        "SEP",
        "OCT",
        "NOV",
        "DEC",
    )
    MONTH_NUMBERS: ClassVar[dict[str, int]] = {month: number for number, month in enumerate(MONTHS, start=1)}
    QUALIFIER_WORDS: ClassVar[dict[str, str]] = {"ABT": "about", "EST": "estimated", "CAL": "calculated"}
    DAY_MONTH_YEAR_PARTS: ClassVar[int] = 3  # kept for the old callers' vocabulary

    value: DateValue

    def __init__(
        self,
        date: str = "",
        precision: str = "exact",
        date2: str | None = None,
        *,
        value: DateValue | None = None,
    ) -> None:
        if value is not None:
            object.__setattr__(self, "value", value)
            return
        text = date.strip()
        if text.startswith("(") and text.endswith(")"):
            object.__setattr__(
                self,
                "value",
                DateValue(
                    calendar="gregorian",
                    type="date",
                    qualifier=None,
                    range_=None,
                    from_=None,
                    to=None,
                    phrase=text[1:-1].strip(),
                ),
            )
            return
        object.__setattr__(self, "value", DateValue.from_legacy(text, precision, date2))

    @property
    def date(self) -> str:
        """The old wire's anchor date when the value fits it, else its ISO
        anchor."""
        triple = self.value.legacy_triple()
        if triple is not None:
            return triple.date
        return DateValue.iso(self.value.from_ or self.value.to)

    @property
    def precision(self) -> str:
        triple = self.value.legacy_triple()
        if triple is not None:
            return triple.precision
        return str(self.value.range_ or self.value.type)

    @property
    def date2(self) -> str | None:
        triple = self.value.legacy_triple()
        return None if triple is None else triple.date2

    @classmethod
    def from_value(cls, value: DateValue) -> GedcomDate:
        """The adapter record for a DateValue."""
        return cls(value=value)

    def to_value(self) -> DateValue:
        """The archive DateValue this GEDCOM date states."""
        return self.value

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> GedcomDate:
        """The date a wire record states — a structured date_json, or the
        older date/precision/date2 shape."""
        if raw.get("date_json") is not None:
            return cls(value=DateValue.from_dict(dict(raw["date_json"])))
        return cls(
            date=str(raw.get("date", "")),
            precision=str(raw.get("precision", "exact")),
            date2=raw.get("date2"),
        )

    @classmethod
    def from_dated_fact(cls, fact: DatedFact) -> GedcomDate:
        """The archive's dated fact as the adapter's date record."""
        return cls(date=fact.date, precision=fact.precision, date2=fact.date2)

    @classmethod
    def from_payload(cls, payload: str) -> GedcomDate:
        """A GEDCOM 7 DATE payload -> the DateValue it states."""
        text = payload.strip()
        calendar = "gregorian"
        calendar_match = _CALENDAR.match(text)
        if calendar_match:
            calendar = calendar_match.group(1).lower()
            text = calendar_match.group(2).strip()
        if text.startswith("(") and text.endswith(")"):
            return cls(
                value=DateValue(
                    calendar=calendar,
                    type="date",
                    qualifier=None,
                    range_=None,
                    from_=None,
                    to=None,
                    phrase=text[1:-1].strip(),
                )
            )
        interpreted = _INTERPRETED.match(text)
        if interpreted:
            phrase = interpreted.group(1).strip()
            inner = cls.from_payload(interpreted.group(2).strip()).value
            inner_calendar = inner.calendar if inner.calendar != "gregorian" else calendar
            return cls(value=replace(inner, calendar=inner_calendar, phrase=phrase))
        qualifier = _QUALIFIER.match(text)
        if qualifier:
            code, rest = qualifier.group(1), qualifier.group(2).strip()
            if code in GedcomDate.QUALIFIER_WORDS:
                return cls(
                    value=DateValue(
                        calendar=calendar,
                        type="date",
                        qualifier=GedcomDate.QUALIFIER_WORDS[code],
                        range_=None,
                        from_=_parts(rest) or None,
                        to=None,
                        phrase=None,
                    )
                )
            if code == "BEF":
                return cls(
                    value=DateValue(
                        calendar=calendar,
                        type="range",
                        qualifier=None,
                        range_="before",
                        from_=None,
                        to=_parts(rest) or None,
                        phrase=None,
                    )
                )
            return cls(
                value=DateValue(
                    calendar=calendar,
                    type="range",
                    qualifier=None,
                    range_="after",
                    from_=_parts(rest) or None,
                    to=None,
                    phrase=None,
                )
            )
        between = _BETWEEN.match(text)
        if between:
            return cls(
                value=DateValue(
                    calendar=calendar,
                    type="range",
                    qualifier=None,
                    range_="between",
                    from_=_parts(between.group(1)) or None,
                    to=_parts(between.group(2)) or None,
                    phrase=None,
                )
            )
        period = PERIOD_RE.match(text)
        if period:
            return cls(value=_period_value(calendar, _parts(period.group(1)), _parts(period.group(2))))
        from_only = _FROM_ONLY.match(text)
        if from_only:
            return cls(value=_period_value(calendar, _parts(from_only.group(1)), None))
        to_only = _TO_ONLY.match(text)
        if to_only:
            return cls(value=_period_value(calendar, None, _parts(to_only.group(1))))
        return cls(
            value=DateValue(
                calendar=calendar,
                type="date",
                qualifier=None,
                range_=None,
                from_=_parts(text) or None,
                to=None,
                phrase=None,
            )
        )

    def payload(self) -> str:
        """The GEDCOM 7 DATE payload this DateValue states — every form:
        about/estimated/calculated -> ABT/EST/CAL, before/after/between,
        periods FROM/TO, phrases ``(…)`` or ``INT … (…)``, calendars
        ``@#D…@``."""
        prefix = "" if self.value.calendar in ("", "gregorian") else f"@#D{self.value.calendar.upper()}@ "
        return prefix + self._body(self.value)

    @staticmethod
    def _body(value: DateValue) -> str:
        if value.phrase and not (value.from_ or value.to):
            return f"({value.phrase})"
        if value.phrase:
            return f"INT {value.phrase} ({GedcomDate._body(replace(value, phrase=None))})"
        if value.type == "range":
            if value.range_ == "before":
                return f"BEF {_date_payload(value.to)}"
            if value.range_ == "after":
                return f"AFT {_date_payload(value.from_)}"
            if value.range_ == "between":
                return f"BET {_date_payload(value.from_)} AND {_date_payload(value.to)}"
        if value.type == "period":
            if value.from_ and value.to:
                return f"FROM {_date_payload(value.from_)} TO {_date_payload(value.to)}"
            if value.from_:
                return f"FROM {_date_payload(value.from_)}"
            if value.to:
                return f"TO {_date_payload(value.to)}"
            return ""
        body = _date_payload(value.from_)
        if value.qualifier == "about":
            return f"ABT {body}"
        if value.qualifier == "estimated":
            return f"EST {body}"
        if value.qualifier == "calculated":
            return f"CAL {body}"
        return body

    def to_dict(self) -> dict[str, Any]:
        """The date as its wire record — the old triple for the forms it
        states, or ``date_json`` + ``date_text`` for the richer forms."""
        triple = self.value.legacy_triple()
        if triple is not None:
            return triple.to_dict()
        # lucidlint: ignore record-shape the GEDCOM island's richer date wire is date_json + date_text
        return {"date_json": self.value.to_dict(), "date_text": date_text(self.value)}


def _period_value(calendar: str, start: dict[str, int] | None, end: dict[str, int] | None) -> DateValue:
    return DateValue(
        calendar=calendar,
        type="period",
        qualifier=None,
        range_=None,
        from_=start or None,
        to=end or None,
        phrase=None,
    )
