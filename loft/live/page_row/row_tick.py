"""One reviewer's tick on one row, before the service stamps it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True)
class RowTick:
    """The tick a review surface sends: which row, and checked or unchecked."""

    STATES: ClassVar[tuple[str, ...]] = ("checked", "unchecked")

    ordinal: int
    state: str = "checked"

    def __post_init__(self) -> None:
        if self.state not in RowTick.STATES:
            raise ValueError(f"unknown row check state: {self.state!r}")
        if self.ordinal < 1:
            raise ValueError(f"a row tick needs a row ordinal: {self.ordinal!r}")
