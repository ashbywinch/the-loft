"""The document grouping scorer (TECHSPEC §16.14).

The guess's model flags (greeting/sign-off boundaries) decide text-only
grouping; the scorer adds the physical evidence the model never sees —
the full page sequence (photo pages included), the paper sizes, and the
page numbers. Evidence priority (user):

1. Duplex sides — a photo/drawing page adjacent to a text page of the
   same paper is the two sides of one sheet: same document, the picture
   side first. Fires only on the duplex cue — never random association.
2. Paper size — different papers are probably not the same document.
3. Page numbers — a page starting "2" continues its document; a fresh
   "1" starts one.
4. The model's greeting/sign-off flags — the fallback for text pages.

A pair with no evidence follows the model's flags. Out-of-order or
missing pages simply score lower — the scorer never invents a
relationship (the graceful-degradation rule)."""

from __future__ import annotations

from loft.pipeline.grouping.first_page_number import first_page_number
from loft.pipeline.grouping.grouping_scorer import GroupingScorer
from loft.pipeline.grouping.score_boundaries import score_boundaries

__all__ = ["first_page_number", "GroupingScorer", "score_boundaries"]
