"""The remote re-read command: re-validate the corrected rows and apply them.

The Worker runs the shared TS row-adjust engine and the VLM, then queues the
drawn lines and per-row text. The laptop is the writer: it rebuilds the
corrected rows with the domain `Rows.adjust` over its own reading words,
checks the text covers exactly those rows, and writes the correction blob and
the new reading in one base-guarded change — a stale command parks, a human
correction made since the request is never overwritten.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from loft.document.page_size import PageSize
from loft.document.reading_line import ReadingLine
from loft.document.row_adjustments import RowAdjustments
from loft.document.rows.rows import Rows
from loft.live.errors import Conflict, StaleVersion
from loft.live.outbox.command_request import CommandRequest
from loft.records.rows_reading import RowsReading


@dataclass(frozen=True)
class _RereadInput:
    """The validated lines and per-row text a remote re-read carries."""

    adjustments: RowAdjustments
    texts: dict[int, str]


class RereadCommand:
    """Apply one `page.reread` command inside its change."""

    def __init__(self, change: Any, request: CommandRequest) -> None:
        self.change: Any = change
        self.request: CommandRequest = request

    def run(self) -> None:
        parsed = self._parse()
        page = self.change.pages.require(self.request.target_id)
        base = page.revision if self.request.base_version is None else self.request.base_version
        if page.revision != base:
            raise StaleVersion(current=page, base=base)
        reading = self.change.pages.reading_blob(page.page_id)
        if reading is None:
            raise Conflict(f"page {page.page_id} has no reading to re-read")
        if not reading.words:
            raise Conflict(f"page {page.page_id} has no words to re-read")
        rows = Rows.from_words(list(reading.words), PageSize(reading.width, reading.height)).adjust(parsed.adjustments)
        expected = set(range(1, len(rows) + 1))
        if set(parsed.texts) != expected:
            raise ValueError(f"page.reread texts must cover rows 1..{len(rows)} exactly, got {sorted(parsed.texts)}")
        lines = [
            ReadingLine(
                index=index,
                text=parsed.texts[row.number],
                box=[row.band.x0, row.band.y0, row.band.x1, row.band.y1],
                orientation=0,
                box_source="rows-adjusted",
                words=[],
                kind=row.kind,
            ).to_dict()
            for index, row in enumerate(rows)
        ]
        blob = (json.dumps(parsed.adjustments.to_dict(), ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        corrected = hashlib.sha256(blob).hexdigest()
        updated = RowsReading(
            page=reading.page,
            width=reading.width,
            height=reading.height,
            rotation=page.rotation,
            revision=base + 1,
            corrected=corrected,
            lines=lines,
            words=tuple(reading.words),
        )
        self.change.pages.save(
            page,
            reading=updated,
            adjustment=blob,
            adjustment_at=datetime.now(UTC).isoformat(),
            base=base,
        )

    def _parse(self) -> _RereadInput:
        raw_lines = self.request.payload.get("lines")
        if not isinstance(raw_lines, list):
            raise ValueError("page.reread needs a lines list")
        try:
            adjustments = RowAdjustments.from_dict({"lines": raw_lines})
        except ValueError as error:
            raise ValueError(f"page.reread lines are invalid: {error}") from error
        if not adjustments.lines:
            raise ValueError("page.reread needs at least one drawn row line")
        raw_texts = self.request.payload.get("texts")
        if not isinstance(raw_texts, dict):
            raise ValueError("page.reread needs a texts object")
        texts: dict[int, str] = {}
        for key, value in raw_texts.items():
            if not isinstance(key, str):
                raise ValueError(f"page.reread text key must be an ordinal: {key!r}")
            try:
                ordinal = int(key)
            except ValueError as error:
                raise ValueError(f"page.reread text key must be an ordinal: {key!r}") from error
            if ordinal < 1:
                raise ValueError(f"page.reread text key must be positive: {key!r}")
            if not isinstance(value, str):
                raise ValueError(f"page.reread row {ordinal} text must be a string")
            texts[ordinal] = value
        return _RereadInput(adjustments=adjustments, texts=texts)
