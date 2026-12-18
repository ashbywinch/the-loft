"""RenderStyle."""

from __future__ import annotations

import colorsys
from dataclasses import dataclass

import PIL

from loft.document.colour import Colour


@dataclass(frozen=True)
class RenderStyle:
    """How much of the join band to draw, and how opaque the tint is."""

    # Pillow 9.2 added the size argument to ImageFont.load_default - earlier
    # Pillows take no size. A version capability, checked once - never an
    # exception-based fallback (the try/except was an invisible swallow).
    PILLOW_HAS_SIZEABLE_DEFAULT_FONT = tuple(int(part) for part in PIL.__version__.split(".")) >= (9, 2)

    tint: int = 55  # 0-255: the row colour's alpha over the paper

    def colour(self, index: int) -> Colour:
        """A distinct hue per row, spaced by the golden ratio so neighbours
        never share one - alpha included."""
        r, g, b = colorsys.hsv_to_rgb((index * 0.618) % 1.0, 0.62, 0.95)
        return Colour(int(r * 255), int(g * 255), int(b * 255), self.tint)
