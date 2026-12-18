"""Rendering writing rows for the reviewer's eyes.

A row's box is drawn as the bounding boxes of its words joined by the
smallest possible band: between two adjacent words, a rectangle as tall as the
SHORTER of the two (never spanning the gap's full height), centred on their
overlap. Each row gets a faint background tint of its own colour - no outline,
so the page's ink stays the loudest thing. Yellow lines, when given, are drawn
numbered, so a reviewer can say "line 12 is wrong" precisely.

Rendering only: no judgement about what is or isn't a line lives here."""

from __future__ import annotations

from loft.document.rows.render.render_rows import render_rows
from loft.document.rows.render.render_style import RenderStyle
from loft.document.rows.render.row_tints import row_tints
from loft.document.rows.render.tint_row import tint_row

__all__ = ["render_rows", "RenderStyle", "row_tints", "tint_row"]
