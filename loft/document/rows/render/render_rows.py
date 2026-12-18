"""render_rows."""

from __future__ import annotations

from collections.abc import Sequence

from PIL import Image, ImageDraw, ImageFont

from loft.document.row import Row
from loft.document.rows.render.constants import DEFAULT_STYLE
from loft.document.rows.render.render_style import RenderStyle
from loft.document.rows.render.tint_row import tint_row


def render_rows(
    page: Image.Image,
    rows: Sequence[Row],
    strokes: Sequence[Sequence[tuple[float, float]]] | None = None,
    style: RenderStyle = DEFAULT_STYLE,
) -> Image.Image:
    """The page with every row's box drawn as a faint tinted union of its
    words, and - when strokes are given - the yellow lines drawn numbered.
    Returns a copy; the input page is untouched.

    The tint is a translucent overlay COMMITTED ONLY BY COMPOSITION: a plain
    convert("RGB") after drawing discards alpha, and the colour would land on
    the page at full opacity - covering the very ink it is meant to tint.
    """
    page_rgba = page.convert("RGBA")
    overlay = Image.new("RGBA", page_rgba.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    for row_index, row in enumerate(rows):
        tint_row(draw, row, style.colour(row_index))
    canvas = Image.alpha_composite(page_rgba, overlay)
    if strokes is not None:
        draw = ImageDraw.Draw(canvas)
        font = _stroke_font()
        for number, stroke in enumerate(strokes):
            points = [(x, y) for x, y in stroke]
            draw.line(points, fill=(250, 210, 30), width=7)
            if points:
                # the number sits in the gutter IMMEDIATELY LEFT of the line's
                # own words, centred on the line's band: far enough to never
                # touch the ink, close enough that the eye assigns it instantly
                left = min(px for px, _ in points)
                band = min(py for _, py in points), max(py for _, py in points)
                mid = (band[0] + band[1]) / 2
                draw.ellipse([left - 96, mid - 36, left - 10, mid + 36], fill=(255, 255, 255))
                draw.text((left - 88, mid - 27), f"{number:02d}", fill=(0, 0, 0), font=font)
    return canvas.convert("RGB")


def _stroke_font() -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """The stroke numbers' font: the size-capable default when the Pillow
    in use has one (9.2+), else the plain unscaled default."""
    if RenderStyle.PILLOW_HAS_SIZEABLE_DEFAULT_FONT:
        return ImageFont.load_default(size=52)
    return ImageFont.load_default()
