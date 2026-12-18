"""adjusted_rows."""

from __future__ import annotations

import json

from loft.archive.compat_pages.page_export_error import PageExportError
from loft.document.page_size import PageSize
from loft.document.row_adjustments import RowAdjustments
from loft.document.rows.rows import Row, Rows
from loft.document.traces import Traces
from loft.records.rows_reading import RowsReading


def adjusted_rows(reading: RowsReading, drawn: str) -> list[Row]:
    """The correction's rows: the reading's lines regrouped by the drawn
    lines, exactly as `Rows.adjust` builds them for the response. A reading
    with no words cannot produce them — the correction would silently drop
    every word, so it fails loud instead."""
    if not reading.words:
        raise PageExportError(f"page {reading.page} has no words to derive its corrected rows from")
    adjustments = RowAdjustments.from_dict(json.loads(drawn))
    traces = Traces(
        words=reading.words,
        adjustments=adjustments,
        page_size=PageSize(reading.width, reading.height),
    )
    return Rows.from_traces(traces).adjust(adjustments)
