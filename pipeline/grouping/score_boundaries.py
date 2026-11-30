"""score_boundaries."""

from __future__ import annotations

from collections.abc import Mapping

from document.page_size import PageSize
from pipeline.boundary import Boundary
from pipeline.grouping.grouping_scorer import GroupingScorer
from pipeline.page_flag import PageFlag


def score_boundaries(
    pages: list[str],
    kinds: dict[str, str],
    dims: Mapping[str, PageSize],
    texts: dict[str, str | None],
    flags: Mapping[str, PageFlag],
) -> list[Boundary]:
    """Group the FULL page sequence (photos included, in scan order) into
    documents by the evidence hierarchy. Returns the boundaries list —
    the same shape the guess stage publishes. ``flags`` is the model's
    per-page boundary report (text pages only); ``dims`` the image
    sizes; ``texts`` the corrected page text (None for photos)."""
    return GroupingScorer(kinds, dims, texts, flags).score(pages)
