"""An insertion link: where a phrase was placed relative to a target row."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar


def row_link_id(page_id: str, insertion_row: int) -> str:
    """The link's stable id — its page and the row it is inserted into."""
    return f"{page_id}#link-{insertion_row}"


@dataclass(frozen=True)
class RowLink:
    """One insertion link: the row the phrase sits in, the target row and the
    character offset in it, and the reviewer's state for that placement.

    The link is the page's child record; its id is derived from the page and
    the insertion row, so a page holds one link per placed interjection."""

    STATES: ClassVar[tuple[str, ...]] = ("proposed", "unset", "confirmed")

    page_id: str
    insertion_row: int
    target_row: int | None
    char_offset: int | None
    state: str
    event_seq: int = 0

    def __post_init__(self) -> None:
        if self.state not in RowLink.STATES:
            raise ValueError(f"unknown row link state: {self.state!r}")
        if self.insertion_row < 0:
            raise ValueError(f"a row link needs its insertion row: {self.insertion_row!r}")

    @property
    def link_id(self) -> str:
        return row_link_id(self.page_id, self.insertion_row)

    def to_dict(self) -> dict[str, Any]:
        return {
            "insertion_row": self.insertion_row,
            "target_row": self.target_row,
            "char_offset": self.char_offset,
            "state": self.state,
        }

    @classmethod
    def from_dict(cls, page_id: str, raw: dict[str, Any]) -> RowLink:
        """The link a page event states."""
        target = raw.get("target_row")
        offset = raw.get("char_offset")
        return cls(
            page_id=page_id,
            insertion_row=int(raw["insertion_row"]),
            target_row=None if target is None else int(target),
            char_offset=None if offset is None else int(offset),
            state=str(raw["state"]),
        )
