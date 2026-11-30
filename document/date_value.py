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
from typing import Any


@dataclass(frozen=True)
class DateValue:
    """One date as the archive stores it: its kind, its parts and its phrase."""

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
