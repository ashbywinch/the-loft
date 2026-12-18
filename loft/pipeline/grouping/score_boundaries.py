"""score_boundaries."""

from __future__ import annotations

from loft.document.page_size import PageSize
from loft.pipeline.grouping.grouping_scorer import GroupingScorer
from loft.records.boundary import Boundary
from loft.records.page_flag import PageFlag


def score_boundaries(
    pages: list[str],
    kinds: dict[str, str],
    # lucidlint: ignore record-shape dims is page -> PageSize; the value type names each entry, no collection class
    dims: dict[str, PageSize],
    texts: dict[str, str | None],
    # lucidlint: ignore record-shape flags is page -> PageFlag; the value type names each entry, no collection class
    flags: dict[str, PageFlag],
) -> list[Boundary]:
    """Group the FULL page sequence (photos included, in scan order) into
    documents by the evidence hierarchy. Returns the boundaries list —
    the same shape the guess stage publishes. ``flags`` is the model's
    per-page boundary report (text pages only); ``dims`` the image
    sizes; ``texts`` the corrected page text (None for photos)."""
    return GroupingScorer(kinds, dims, texts, flags).score(pages)
