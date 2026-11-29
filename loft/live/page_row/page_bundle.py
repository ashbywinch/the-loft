"""PageBundle."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.page_row.adjustment_state import AdjustmentState
from loft.live.page_row.page_row import PageRow
from loft.live.page_row.page_state import PageState
from loft.live.page_row.reading_state import ReadingState


@dataclass(frozen=True)
class PageBundle:
    """One page's aggregate: its state, reading, rows and correction."""

    page: PageState
    reading: ReadingState | None
    rows: tuple[PageRow, ...]
    adjustment: AdjustmentState | None
