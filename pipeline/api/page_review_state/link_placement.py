"""One insertion link as the surface sends it."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from loft.live.page_row import RowLink


@dataclass(frozen=True)
class LinkPlacement:
    """One insertion link: the row the phrase sits in, its target and character
    offset, and the reviewer's state."""

    insertion_row: int
    target_row: int | None
    char_offset: int | None
    state: str

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> LinkPlacement:
        insertion = raw.get("insertion_row")
        if not isinstance(insertion, int) or isinstance(insertion, bool) or insertion < 1:
            raise ValueError(f"a link must name an insertion row >= 1: {insertion!r}")
        target = raw.get("target_row")
        if target is not None and (not isinstance(target, int) or isinstance(target, bool) or target < 1):
            raise ValueError(f"a link target must be a row >= 1: {target!r}")
        offset = raw.get("char_offset")
        if offset is not None and (not isinstance(offset, int) or isinstance(offset, bool) or offset < 0):
            raise ValueError(f"a link offset must be a non-negative integer: {offset!r}")
        state = raw.get("state")
        if state not in RowLink.STATES:
            raise ValueError(f"unknown link state: {state!r}")
        return cls(insertion_row=insertion, target_row=target, char_offset=offset, state=str(state))

    def to_row(self, page_id: str) -> RowLink:
        """The store record this link states."""
        return RowLink(
            page_id=page_id,
            insertion_row=self.insertion_row,
            target_row=self.target_row,
            char_offset=self.char_offset,
            state=self.state,
        )
