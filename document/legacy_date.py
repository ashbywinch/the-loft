"""The old flat date triple — the derived date/precision/date2 projection."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class LegacyDate:
    """A date in the old flat columns: date, precision and an upper bound."""

    date: str
    precision: str
    date2: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """The old wire shape — date2 only when the precision states a bound."""
        out: dict[str, Any] = {"date": self.date, "precision": self.precision}
        if self.date2:
            out["date2"] = self.date2
        return out
