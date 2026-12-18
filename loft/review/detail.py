"""One thing the family remembers about a claim's subject — the population
phase's output.

A detail is their words, recorded verbatim and attributed to whoever said
them, with the day they said it. It is never a summary the machine wrote.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Detail:
    """One remembered fact, date, relation or story, in the family's words."""

    text: str
    by: str
    when: str

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("a detail is the family's words")
        if not self.by.strip():
            raise ValueError("a detail names who remembered it")
        if not self.when.strip():
            raise ValueError("a detail records the day it was told")

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Detail:
        """The detail a wire record states."""
        return cls(
            text=str(raw.get("text", "")),
            by=str(raw.get("by", "")),
            when=str(raw.get("when", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        """The detail as its wire record."""
        return {"text": self.text, "by": self.by, "when": self.when}
