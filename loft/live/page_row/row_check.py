"""One reviewer's tick on one row."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from loft.live.page_row.row_tick import RowTick


@dataclass(frozen=True)
class RowCheck:
    """A reviewer's tick on a row: who, which row, the state and when.

    The tick is per reviewer and keyed by the row's ordinal: two reviewers on
    one page keep their own ticks (TECHSPEC/05 §18.4), and a re-read that
    rewrites the row does not carry another reviewer's verdict."""

    STATES: ClassVar[tuple[str, ...]] = RowTick.STATES

    page_id: str
    ordinal: int
    reviewer_person_id: str
    state: str
    at: str
    event_seq: int = 0

    def __post_init__(self) -> None:
        if self.state not in RowCheck.STATES:
            raise ValueError(f"unknown row check state: {self.state!r}")
        if self.ordinal < 0:
            raise ValueError(f"a row check needs a row ordinal: {self.ordinal!r}")
        if not self.reviewer_person_id.strip():
            raise ValueError("a row check needs its reviewer")

    def to_dict(self) -> dict[str, Any]:
        return {
            "ordinal": self.ordinal,
            "reviewer_person_id": self.reviewer_person_id,
            "state": self.state,
            "at": self.at,
        }

    @classmethod
    def from_dict(cls, page_id: str, raw: dict[str, Any]) -> RowCheck:
        """The check a page event states."""
        return cls(
            page_id=page_id,
            ordinal=int(raw["ordinal"]),
            reviewer_person_id=str(raw["reviewer_person_id"]),
            state=str(raw["state"]),
            at=str(raw.get("at") or ""),
        )
