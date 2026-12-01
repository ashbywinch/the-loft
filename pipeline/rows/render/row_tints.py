"""row_tints."""

from __future__ import annotations

from collections.abc import Sequence

from document.row import Row
from document.row_tint import RowTint
from pipeline.rows.render.constants import DEFAULT_STYLE
from pipeline.rows.render.render_style import RenderStyle


def row_tints(rows: Sequence[Row], style: RenderStyle = DEFAULT_STYLE) -> list[RowTint]:
    """The rows as their tint records, in reading order — the colour and the
    rectangles each row is drawn as. The pipeline paints them here; the review
    screen draws the same records in SVG, serialised at that boundary."""
    return [RowTint.of(row, style.colour(index)) for index, row in enumerate(rows)]
