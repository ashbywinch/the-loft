"""adjusted_rows."""

from __future__ import annotations

import json
from typing import Any

from document.page_size import PageSize
from document.row_adjustments import RowAdjustments
from document.traces import Traces
from document.words import Words
from loft.live.compat_pages.page_export_error import PageExportError
from pipeline.rows.rows import Row, Rows
from pipeline.rows_reading import RowsReading


# lucidlint: ignore record-shape the old table's adjusted_rows wire; the compatibility format is the contract
def adjusted_rows(blob: dict[str, Any], drawn: str) -> list[Row]:
    """The correction's rows: the reading's lines regrouped by the drawn
    lines, exactly as `Rows.adjust` builds them for the response. A reading
    with no words cannot produce them — the correction would silently drop
    every word, so it fails loud instead."""
    if not blob.get("words"):
        raise PageExportError(f"page {blob.get('page', '')} has no words to derive its corrected rows from")
    reading = RowsReading.from_dict(blob)
    adjustments = RowAdjustments.from_dict(json.loads(drawn))
    traces = Traces(
        words=tuple(Words.from_dict({"words": blob.get("words") or []})),
        adjustments=adjustments,
        page_size=PageSize(reading.width, reading.height),
    )
    return Rows.from_traces(traces).adjust(adjustments)
