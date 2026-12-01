"""PageCompatibility."""

from __future__ import annotations

import json
from pathlib import Path

from loft.live.compat_pages.adjusted_rows import adjusted_rows
from loft.live.protocols import PageStore
from pipeline.api.sync import BatchReadings
from pipeline.rows.rows import Rows
from tools.atomic import atomic_write


class PageCompatibility:
    """Write one page's correction into the old work tree."""

    def __init__(self, store: PageStore, work_dir: Path) -> None:
        self.store: PageStore = store
        self.work_dir: Path = work_dir

    def write(self, page_id: str) -> tuple[str, ...]:
        """Write the page's drawn lines and the rows they made; return the
        paths written. An uncorrected page writes nothing."""
        page = self.store.pages.get(page_id)
        adjustment = self.store.pages.adjustment(page_id)
        reading = self.store.pages.reading_blob(page_id)
        if page is None or adjustment is None or reading is None:
            return ()
        drawn = self.store.content.get(adjustment.sha256).decode("utf-8")
        batch_id, page_name = page_id.split("/", 1)
        readings = BatchReadings(self.work_dir, batch_id)
        adjustments_path = readings.adjustments_path(page_name)
        atomic_write(adjustments_path, drawn)
        rows_path = readings.adjusted_rows_path(page_name)
        atomic_write(
            rows_path, json.dumps(Rows.to_dict(adjusted_rows(reading, drawn)), ensure_ascii=False, indent=1) + "\n"
        )
        return (str(adjustments_path), str(rows_path))
