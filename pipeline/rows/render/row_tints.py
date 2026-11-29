"""row_tints."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from document.row import Row
from document.row_tint import RowTint
from pipeline.rows.render.constants import DEFAULT_STYLE
from pipeline.rows.render.render_style import RenderStyle


# lucidlint: ignore record-shape the tint wire the render reads
def row_tints(rows: Sequence[Row], style: RenderStyle = DEFAULT_STYLE) -> list[dict[str, Any]]:
    """The rows as their wire tint records, in reading order — the colour and
    the rectangles each row is drawn as. The pipeline paints them here; the
    review screen draws the same records in SVG."""
    return [RowTint.of(row, style.colour(index)).to_dict() for index, row in enumerate(rows)]
