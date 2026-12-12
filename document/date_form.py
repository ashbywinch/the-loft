"""The archive's date forms and their precision vocabulary.

Domain rules, shared by every record that states a date: the flexible forms
(`YYYY`, `YYYY-MM`, `YYYY-MM-DD`) and what a precision can prove. The review's
facts, a dated fact and the item all read this one definition.
"""

from __future__ import annotations

import datetime
import re

# The date-precision vocabulary (GEDCOM alignment): exact /
# month / year express granularity (a year-only date is exact at year
# granularity, never uncertainty); approx = about; before / after / between
# carry bounds the artifacts actually state ("Aft. 1881", "Bet. 1880-1881").
# ``between`` carries the upper bound in date2.
PRECISIONS = frozenset({"exact", "month", "year", "approx", "before", "after", "between"})

_DATE_RE = re.compile(r"(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?")


def viable_date(value: str, months_in_year: int = 12) -> bool:
    """A real calendar date in the archive's flexible forms: YYYY,
    YYYY-MM, or YYYY-MM-DD with valid month and day — 2026-99-99 and
    2026-02-31 are not dates. The granularity stays the precision's
    business; the form just has to be true."""
    m = _DATE_RE.fullmatch(value)
    if not m:
        return False
    # capture groups: 1 year, 2 month, 3 day — (\d{4})(?:-(\d{2})(?:-(\d{2}))?)?
    month, day = m.group(2), m.group(3)
    if month and not 1 <= int(month) <= months_in_year:
        return False
    if day:
        try:
            datetime.date(int(m.group(1)), int(month), int(day))
        except ValueError:
            return False
    return True


def granularity_length(
    precision: str,
    lengths: dict[str, int] | None = None,
) -> int | None:
    """How long a date must be to prove `precision` (None for the qualifiers,
    which accept any granularity). The table is the caller's, defaulted here:
    a module constant would be one shared object every reader depends on."""
    table = lengths if lengths is not None else {"exact": 10, "month": 7, "year": 4}
    return table.get(precision)
