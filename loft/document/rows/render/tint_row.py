"""tint_row."""

from __future__ import annotations

from PIL import ImageDraw

from loft.document.colour import Colour
from loft.document.row import Row
from loft.document.row_tint import RowTint


def tint_row(draw: ImageDraw.ImageDraw, row: Row, colour: Colour) -> None:
    """One row as tinted rectangles: each word's bounds, joined by the minimal
    bands (`Row.tint_rects`, the same rectangles the review screen draws). No
    outline: the ink stays the loudest thing on the page."""
    tint = RowTint.of(row, colour)
    for rect in tint.rects:
        draw.rectangle([rect.x0, rect.y0, rect.x1, rect.y1], fill=tint.colour)
