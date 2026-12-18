"""One placement position a word's chip may take.

`candidates` returns them in the plan's order — "above, below, left, right,
then further along the perimeter" — and the first whose rect collides with no
other word's box wins. The verdict is the position's name; the rect is the
chip's footprint there, in section px.
"""

from __future__ import annotations

from dataclasses import dataclass

from loft.pipeline.numbering_box import Box


@dataclass(frozen=True)
class NumberingCandidate:
    """One candidate position for a word's chip."""

    verdict: str  # "corner" | "above" | "below" | "left" | "right" | the perimeter names
    rect: Box  # section px: the chip's footprint at this position
