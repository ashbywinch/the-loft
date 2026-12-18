"""reading_rows."""

from __future__ import annotations

import json

from loft.live.page_row.page_row import PageRow
from loft.records.rows_reading import RowsReading


def reading_rows(
    page_id: str,
    reading: RowsReading,
    *,
    revision: int,
    corrected: bool,
) -> tuple[PageRow, ...]:
    """The reading's lines as the queryable rows — the record is the source."""
    return tuple(
        PageRow(
            page_id=page_id,
            ordinal=index + 1,
            source="human" if corrected else "machine",
            trust="guess",
            text=str(line.get("text", "")),
            box=json.dumps(line.get("box"), ensure_ascii=False),
            kind=str(line.get("kind", "body")),
            orientation=int(line.get("orientation", 0)),
            revision=revision,
        )
        for index, line in enumerate(reading.lines)
    )
