"""Rotate a page's reading (its line boxes and word boxes) by quarter turns."""

from __future__ import annotations

from typing import Any

from loft.document.rectangle import Rectangle
from loft.records.rows_reading import RowsReading


def rotate_reading(reading: RowsReading, steps: int) -> RowsReading:
    """The reading after ``steps`` clockwise quarter turns.

    Uses the same box transform as the old rotate path: a line or word at
    ``(x, y)`` in a ``(width, height)`` page moves to
    ``(height - y, x)`` in the swapped frame. The reading is copied, never
    mutated in place."""
    rotated = RowsReading.from_dict(reading.to_dict())
    width, height = rotated.width, rotated.height
    for _ in range(steps % 4):
        lines: list[dict[str, Any]] = []
        for line in rotated.lines:
            moved = dict(line)
            x0, y0, x1, y1 = moved["box"]
            moved["box"] = [height - y1, x0, height - y0, x1]
            lines.append(moved)
        rotated.lines = lines
        for word in rotated.words:
            x0, y0, x1, y1 = word.x0, word.y0, word.x1, word.y1
            word.rect = Rectangle(x0=height - y1, y0=x0, x1=height - y0, y1=x1)
            word.waistline, word.baseline = word.y0, word.y1
        width, height = height, width
    rotated.width, rotated.height = width, height
    return rotated
