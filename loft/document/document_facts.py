"""DocumentFacts — a document's facts, as the review states them.

One record for the one concept: the title, the date and what that date can
prove. It is the value that crosses every seam (the page approval, the
document confirmation, the boundary record, the drafts payload), so a fact is
added here once and read from here everywhere — rather than re-declared at
each payload and silently dropped by one: a fact recorded at one seam and
read at another must be the same value, or the surface shows an empty field
for a fact the archive holds.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, TypedDict

from loft.document.date_form import PRECISIONS, granularity_length, viable_date


class DocumentFactsWire(TypedDict):
    """The one wire shape a document's facts travel in."""

    title: str
    date: str
    date_precision: str


@dataclass(frozen=True)
class DocumentFacts:
    """The facts a document's item is minted with (the review's answers)."""

    title: str = ""
    date: str = ""
    date_precision: str = ""
    by: str = ""
    at: str | None = None

    @classmethod
    def from_wire(cls, raw: Mapping[str, Any] | None) -> DocumentFacts:
        """The facts a payload states: `title`, `date`, `date_precision` —
        the SAME three keys the boundary record and the document row carry,
        so one shape is read and written everywhere."""
        source = raw or {}
        return cls(
            title=str(source.get("title") or ""),
            date=str(source.get("date") or ""),
            date_precision=str(source.get("date_precision") or ""),
        )

    def to_wire(self) -> DocumentFactsWire:
        """The one wire shape: `{"title", "date", "date_precision"}`."""
        return DocumentFactsWire(title=self.title, date=self.date, date_precision=self.date_precision)

    @property
    def stated(self) -> bool:
        """Whether the review stated facts at all (a rejection states none)."""
        return bool(self.title.strip() or self.date.strip() or self.date_precision.strip())

    def validate(self) -> DocumentFacts:
        """The facts an item needs, checked where they are stated: a title, a
        real date, a known precision, and a precision its date can prove."""
        if not self.title.strip():
            raise ValueError("an agreed document needs a title")
        if not self.date.strip():
            raise ValueError("an agreed document needs a date")
        if not viable_date(self.date):
            raise ValueError(f"the date {self.date!r} is not a real year, month or day")
        if self.date_precision not in PRECISIONS:
            raise ValueError(f"date_precision must be one of {sorted(PRECISIONS)}, got {self.date_precision!r}")
        expected = granularity_length(self.date_precision)
        if expected is not None and len(self.date) != expected:
            raise ValueError(f"precision {self.date_precision!r} cannot prove the date {self.date!r}")
        return self
