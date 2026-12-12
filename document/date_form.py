"""The archive's date forms and their precision vocabulary.

Domain rules, shared by every record that states a date: the flexible forms
(`YYYY`, `YYYY-MM`, `YYYY-MM-DD`) and what a precision can prove. The review's
facts, a dated fact and the item all read this one definition.
"""

from __future__ import annotations

import datetime

# The date-precision vocabulary (GEDCOM alignment): exact /
# month / year express granularity (a year-only date is exact at year
# granularity, never uncertainty); approx = about; before / after / between
# carry bounds the artifacts actually state ("Aft. 1881", "Bet. 1880-1881").
# ``between`` carries the upper bound in date2.
PRECISIONS = frozenset({"exact", "month", "year", "approx", "before", "after", "between"})


def viable_date(value: str, months_in_year: int = 12) -> bool:
    """A real calendar date in the archive's flexible forms: `YYYY`,
    `YYYY-MM`, `YYYY-MM-DD` — 2026-02-31 is not a date. The stdlib parses each
    form, so an impossible day is the date parser's own answer, never a
    hand-rolled calendar check; the granularity stays the precision's business
    (docs/coding-standards.md: dates are parsed by a library)."""
    for shape in ("%Y-%m-%d", "%Y-%m", "%Y"):
        try:
            parsed = datetime.datetime.strptime(value, shape)
        except ValueError:
            continue
        # the canonical round-trip is the shape's check: strptime accepts
        # "1963-5", strftime never produces it
        if parsed.strftime(shape) == value:
            return True
    return False


def granularity_length(
    precision: str,
    lengths: dict[str, int] | None = None,
) -> int | None:
    """How long a date must be to prove `precision` (None for the qualifiers,
    which accept any granularity). The table is the caller's, defaulted here:
    a module constant would be one shared object every reader depends on."""
    table = lengths if lengths is not None else {"exact": 10, "month": 7, "year": 4}
    return table.get(precision)
