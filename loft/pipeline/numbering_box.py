"""A box in the numbering tools: a footprint's four edges, in pixels.

A NamedTuple so it still unpacks and indexes like the bare four-tuple the
drawing helpers pass around, while the fields name what each position is —
the class of bug the bare tuple hides (x0 read as y0).
"""

from __future__ import annotations

from typing import NamedTuple


class Box(NamedTuple):
    """A footprint in page or section pixels: x0, y0, x1, y1."""

    x0: float
    y0: float
    x1: float
    y1: float
