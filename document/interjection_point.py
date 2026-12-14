"""Where an interjection goes: the row it goes into, the gap in that row, and
how far the machine has got with it.

The point is the interjection's relationship to the body, so it is a record in
its own right — `target_row` names the row, `char_offset` the character position
in that row's confirmed text (always a word boundary), and `state` says whether
the point is the reader's proposal, still unset for the reviewer, or confirmed.
The offset is absent exactly when the state is `unset`: a point nobody could
place has no position to pretend to.

One link per interjection row (TECHSPEC §16.18). Rows are numbered from 1 (the
numbered read's own numbering), so `target_row` is at least 1. The record keeps
the wire and the invariant in one place, so no caller can write half a point.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar


@dataclass(frozen=True)
class InterjectionPoint:
    """An interjection's point: the target row, its offset in that row, and the
    state (proposed, unset or confirmed)."""

    target_row: int
    char_offset: int | None
    state: str = "proposed"

    STATES: ClassVar[tuple[str, ...]] = ("proposed", "unset", "confirmed")

    def __post_init__(self) -> None:
        if self.state not in self.STATES:
            raise ValueError(f"a point's state {self.state!r} is not one of {self.STATES}")
        if self.target_row < 1:
            raise ValueError(f"a point targets row {self.target_row}; rows are numbered from 1")
        if (self.char_offset is None) != (self.state == "unset"):
            raise ValueError(
                f"a {self.state!r} point {'has' if self.char_offset is not None else 'has no'} offset "
                f"({self.char_offset!r}); unset is the state of a point with no offset"
            )
        if self.char_offset is not None and self.char_offset < 0:
            raise ValueError(f"a point's offset is {self.char_offset}; it cannot precede the row")

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> InterjectionPoint:
        """The point a reading line, a report or a draft carries."""
        return cls(
            target_row=int(raw["target_row"]),
            char_offset=None if raw.get("char_offset") is None else int(raw["char_offset"]),
            state=str(raw.get("state", "proposed")),
        )

    def to_dict(self) -> dict[str, Any]:
        """The point as its wire — the three keys every carrier writes."""
        return {"target_row": self.target_row, "char_offset": self.char_offset, "state": self.state}
