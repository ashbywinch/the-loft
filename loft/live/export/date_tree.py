"""DateTree and date_text."""

from __future__ import annotations

from document.date_value import DateValue
from tools.records import Item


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


def date_text(value: DateValue | None) -> str:
    """The display form of a DateValue — a person reads '14 May 1963'."""
    if value is None:
        return ""
    if value.phrase:
        return value.phrase
    qualifier = value.qualifier
    range_kind = value.range_
    if range_kind == "before":
        return f"before {_parts_text(value.to)}"
    if range_kind == "after":
        return f"after {_parts_text(value.from_)}"
    if range_kind == "between":
        return f"between {_parts_text(value.from_)} and {_parts_text(value.to)}"
    text = _parts_text(value.from_)
    if qualifier == "about":
        return f"about {text}"
    if qualifier in ("estimated", "calculated"):
        return f"{text} ({qualifier})"
    return text


def _parts_text(parts: dict[str, int] | None) -> str:
    if not parts:
        return ""
    year = parts.get("year", "")
    month = parts.get("month")
    day = parts.get("day")
    months = (
        "January",
        "February",
        "March",
        "April",
        "May",
        "June",
        "July",
        "August",
        "September",
        "October",
        "November",
        "December",
    )
    if day and month:
        return f"{day} {months[month - 1]} {year}"
    if month:
        return f"{months[month - 1]} {year}"
    return str(year)
