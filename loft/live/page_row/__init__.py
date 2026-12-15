"""The page projection — the registry's image, its reading and its rows.

TECHSPEC/05 §18.4: `pages` is the page's state, `readings` the full reading
blob's sha and counts, `page_rows` the queryable rows, and `row_adjustments`
the reviewer's drawn lines. The work tree is read once; the blob is the reading
(lines and words together), so a rebuild reads the blob, not the tree."""

from __future__ import annotations

from loft.live.page_row.adjustment_state import AdjustmentState
from loft.live.page_row.page_bundle import PageBundle
from loft.live.page_row.page_projection import PageProjection
from loft.live.page_row.page_row import PageRow
from loft.live.page_row.page_state import PageState
from loft.live.page_row.reading_rows import reading_rows
from loft.live.page_row.reading_state import ReadingState
from loft.live.page_row.row_check import RowCheck
from loft.live.page_row.row_link import RowLink, row_link_id
from loft.live.page_row.row_tick import RowTick

__all__ = [
    "AdjustmentState",
    "PageBundle",
    "PageProjection",
    "PageRow",
    "PageState",
    "reading_rows",
    "ReadingState",
    "RowCheck",
    "RowLink",
    "RowTick",
    "row_link_id",
]
