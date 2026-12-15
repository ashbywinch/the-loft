"""The ticks request body."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from loft.live.page_row import RowTick


@dataclass(frozen=True)
class TicksRequest:
    """The page's ticks for the signed-in reviewer — one request's body."""

    ticks: tuple[RowTick, ...]

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> TicksRequest:
        entries = raw.get("ticks")
        if not isinstance(entries, list):
            raise ValueError("ticks must be a list")
        ticks: list[RowTick] = []
        for entry in entries:
            if not isinstance(entry, Mapping):
                raise ValueError(f"a tick must be an object: {entry!r}")
            ordinal = entry.get("ordinal")
            if not isinstance(ordinal, int) or isinstance(ordinal, bool) or ordinal < 1:
                raise ValueError(f"a tick must name a row ordinal >= 1: {ordinal!r}")
            checked = entry.get("checked")
            if not isinstance(checked, bool):
                raise ValueError(f"a tick must say whether it is checked: {entry!r}")
            ticks.append(RowTick(ordinal=ordinal, state="checked" if checked else "unchecked"))
        return cls(ticks=tuple(ticks))
