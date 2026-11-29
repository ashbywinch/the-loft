"""StaleVersion."""

from __future__ import annotations

from typing import Any

from loft.live.errors.live_error import LiveError


class StaleVersion(LiveError):  # noqa: N818 — the TECHSPEC names this error
    """The base version the caller supplied is no longer current."""

    def __init__(self, current: Any, base: int | None) -> None:
        super().__init__(f"stale version {base}; current is {current!r}")
        self.current: Any = current
        self.base: int | None = base
