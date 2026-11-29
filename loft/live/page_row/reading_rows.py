"""reading_rows."""

from __future__ import annotations

import json
from typing import Any

from loft.live.page_row.page_row import PageRow


def reading_rows(
    page_id: str,
    # lucidlint: ignore record-shape the reading blob wire the page event persists
    blob: dict[str, Any],
    *,
    revision: int,
    corrected: bool,
) -> tuple[PageRow, ...]:
    """The reading's lines as the queryable rows — the blob is the one source."""
    rows: list[PageRow] = []
    for index, line in enumerate(blob.get("lines") or []):
        rows.append(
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
        )
    return tuple(rows)
