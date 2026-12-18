"""The structured date every dated row stores (TECHSPEC/05 §18.4).

An old `date`/`date2`/`date_precision` triple becomes one `DateValue`: the
calendar, the type (date/period/range), the qualifier, the range, the stated
parts and an optional phrase. The flat columns are derived from it, and
`date_text` renders it; the record owns the wire so the identity mapping, the
row writers and the export all read one shape.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, ClassVar

from loft.document.legacy_date import LegacyDate


@dataclass(frozen=True)
class DateValue:
    """One date as the archive stores it: its kind, its parts and its phrase."""

    MONTHS: ClassVar[tuple[str, ...]] = (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    )

    @staticmethod
    def parts(date: str) -> dict[str, int]:
        """The year/month/day an ISO date states, as far as it goes — parsed by
        the standard library over the three forms the date vocabulary states, a
        form carrying the fields it states.

        These dicts ARE the record's ``from``/``to``, so the record reads them:
        the GEDCOM payload this repo exports and the identity projection both
        call this, and an impossible date ("1963-13") has no parts, never a
        guessed number."""
        forms = (
            ("%Y-%m-%d", ("year", "month", "day")),
            ("%Y-%m", ("year", "month")),
            ("%Y", ("year",)),
        )
        for form, keys in forms:
            try:
                parsed = datetime.strptime(str(date).strip(), form)
            except ValueError:
                continue
            # the form's keys are the datetime's own attribute names
            return {key: getattr(parsed, key) for key in keys}
        return {}

    calendar: str
    type: str
    qualifier: str | None
    range_: str | None
    from_: dict[str, int] | None
    to: dict[str, int] | None
    phrase: str | None

    @classmethod
    def from_legacy(
        cls,
        date: str,
        precision: str,
        date2: str | None = None,
        *,
        phrase: str | None = None,
    ) -> DateValue:
        """The structured value for an old date/precision pair — the
        migration mapping: exact/month/year keep only the parts they state;
        approx is about; before/after/between are ranges; period is a period."""
        qualifier = {"approx": "about", "estimated": "estimated", "calculated": "calculated"}.get(precision)
        kind = "date"
        span: str | None = None
        start = cls._stated_parts(date, precision) if date else None
        end = cls.parts(date2) if date2 else None
        if precision in ("before", "after", "between"):
            kind, span = "range", precision
            if precision == "before":
                start, end = None, cls.parts(date)
            elif precision == "after":
                start, end = cls.parts(date), None
        elif precision == "period":
            kind = "period"
        return cls(
            calendar="gregorian",
            type=kind,
            qualifier=qualifier,
            range_=span,
            from_=start,
            to=end,
            phrase=phrase,
        )

    @classmethod
    def _stated_parts(cls, date: str, precision: str) -> dict[str, int]:
        """The parts the precision actually states (a year keeps no month/day)."""
        parts = cls.parts(date)
        if precision == "year":
            return {"year": parts["year"]} if "year" in parts else {}
        if precision == "month":
            return {key: parts[key] for key in ("year", "month") if key in parts}
        return parts

    @staticmethod
    def iso(parts: dict[str, int] | None) -> str:
        """The archive's canonical date form for parts."""
        if not parts or "year" not in parts:
            return ""
        year = int(parts["year"])
        month = parts.get("month")
        day = parts.get("day")
        if month is None:
            return f"{year:04d}"
        if day is None:
            return f"{year:04d}-{int(month):02d}"
        return f"{year:04d}-{int(month):02d}-{int(day):02d}"

    def legacy_triple(self) -> LegacyDate | None:
        """The old date/precision/date2 triple when this value fits it;
        None for the richer forms (estimated/calculated/period/phrase/
        non-Gregorian calendar)."""
        if self.phrase or self.calendar != "gregorian":
            return None
        if self.qualifier in ("estimated", "calculated") or self.type == "period":
            return None
        if self.range_ == "before":
            return LegacyDate(DateValue.iso(self.to), "before")
        if self.range_ == "after":
            return LegacyDate(DateValue.iso(self.from_), "after")
        if self.range_ == "between":
            return LegacyDate(DateValue.iso(self.from_), "between", DateValue.iso(self.to))
        date = DateValue.iso(self.from_)
        precision = (
            "exact"
            if self.from_ and "day" in self.from_
            else "month"
            if self.from_ and "month" in self.from_
            else "year"
        )
        if self.qualifier == "about":
            precision = "approx"
        return LegacyDate(date, precision)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> DateValue:
        """The value a date_json wire record states."""
        return cls(
            calendar=str(raw.get("calendar") or "gregorian"),
            type=str(raw.get("type") or "date"),
            qualifier=None if raw.get("qualifier") is None else str(raw["qualifier"]),
            range_=None if raw.get("range") is None else str(raw["range"]),
            from_=None if raw.get("from") is None else {str(k): int(v) for k, v in dict(raw["from"]).items()},
            to=None if raw.get("to") is None else {str(k): int(v) for k, v in dict(raw["to"]).items()},
            phrase=None if raw.get("phrase") is None else str(raw["phrase"]),
        )

    def to_dict(self) -> dict[str, Any]:
        # The keys are the schema's (TECHSPEC/05 §18.4): every stored date_json
        # and the app read ``from``/``range``. ``from`` is a Python keyword, so
        # no field can spell it; the underscored fields and this alias are the
        # only mapping, not a name the code could have chosen differently.
        # lucidlint: ignore record-shape the date_json schema's keys — "from" is a keyword, no field can spell it (#143)
        return {
            "calendar": self.calendar,
            "type": self.type,
            "qualifier": self.qualifier,
            "range": self.range_,
            "from": self.from_,
            "to": self.to,
            "phrase": self.phrase,
        }
