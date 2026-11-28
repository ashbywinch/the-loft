"""The structured date every dated row stores (TECHSPEC/05 §18.4).

An old `date`/`date2`/`date_precision` triple becomes one `DateValue`: the
calendar, the type (date/period/range), the qualifier, the range, the stated
parts and an optional phrase. The flat columns are derived from it, and
`date_text` renders it; the record owns the wire so the identity mapping, the
row writers and the export all read one shape.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DateValue:
    """One date as the archive stores it: its kind, its parts and its phrase."""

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
