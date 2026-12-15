"""PageBundle."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.page_row.adjustment_state import AdjustmentState
from loft.live.page_row.page_row import PageRow
from loft.live.page_row.page_state import PageState
from loft.live.page_row.reading_state import ReadingState
from loft.live.page_row.row_check import RowCheck
from loft.live.page_row.row_link import RowLink


@dataclass(frozen=True)
class PageBundle:
    """One page's aggregate: its state, reading, rows and correction.

    ``restart`` is a stage restart: the state is written and the reading, rows
    and correction it carried before are cleared (a content-changed pile
    restarts from the new image)."""

    page: PageState
    reading: ReadingState | None
    rows: tuple[PageRow, ...]
    adjustment: AdjustmentState | None
    checks: tuple[RowCheck, ...] = ()
    links: tuple[RowLink, ...] = ()
    restart: bool = False
