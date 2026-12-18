"""DateTree and date_text."""

from __future__ import annotations

from loft.document.date_text import date_text
from loft.records.records import Item

__all__ = ["DateTree", "date_text"]


class DateTree:
    """The date partitioner: `All Time` split at 200 items, never recomputed."""

    SPLIT_AT = 200
    MIN_SIDE = 0.4

    def __init__(self, items: tuple[Item, ...]) -> None:
        self.leaves: dict[str, str] = {}
        self._split("All Time", list(items))

    def leaf(self, item: Item) -> str:
        return self.leaves.get(item.id, "All Time")

    def _balanced(self, left: list[Item], right: list[Item], total: int) -> bool:
        """Both sides hold at least MIN_SIDE of the dated items — a split that
        leaves a sliver side is not a tree a reader can use."""
        return len(left) / total >= self.MIN_SIDE and len(right) / total >= self.MIN_SIDE

    def _split(self, prefix: str, items: list[Item]) -> None:
        if len(items) <= self.SPLIT_AT:
            self._assign(prefix, items)
            return
        dated = [item for item in items if item.date]
        undated = [item for item in items if not item.date]
        self._assign(prefix, undated)
        if len(dated) <= 1:
            self._assign(prefix, dated)
            return
        dates = sorted(item.date for item in dated)
        median = dates[len(dates) // 2]
        label = f"{median[:7]}-01" if len(median) >= 7 else median
        left = [item for item in dated if item.date < label]
        right = [item for item in dated if item.date >= label]
        if not self._balanced(left, right, len(dated)):
            label = median
            left = [item for item in dated if item.date < label]
            right = [item for item in dated if item.date >= label]
        if not self._balanced(left, right, len(dated)):
            self._assign(prefix, dated)
            return
        self._split(f"{prefix}/Before {label}", left)
        self._split(f"{prefix}/On or after {label}", right)

    def _assign(self, prefix: str, items: list[Item]) -> None:
        for item in items:
            self.leaves[item.id] = prefix
