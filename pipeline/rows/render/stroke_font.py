"""stroke_font."""

from __future__ import annotations

from PIL import ImageFont

from pipeline.rows.render.render_style import RenderStyle


def stroke_font() -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    """The stroke numbers' font: the size-capable default when the Pillow
    in use has one (9.2+), else the plain unscaled default."""
    if RenderStyle.PILLOW_HAS_SIZEABLE_DEFAULT_FONT:
        return ImageFont.load_default(size=52)
    return ImageFont.load_default()
