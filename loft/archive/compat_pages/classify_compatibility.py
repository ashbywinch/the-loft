"""ClassifyCompatibility."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from loft.live.atomic import atomic_write
from loft.live.protocols import BatchStore
from loft.pipeline.artefacts import BatchArtefacts


class ClassifyCompatibility:
    """Write a batch's `classify.json` from the pages' categories.

    The record is the old writer's: one entry per classified page, in the
    batch's page order, and no entry for a page the classifier has not named
    yet. The file's readers (`stage_table`, the chain, the sync API) see the
    shape they always did."""

    def __init__(self, store: BatchStore, work_dir: Path) -> None:
        self.store: BatchStore = store
        self.work_dir: Path = work_dir

    def write(self, batch_id: str) -> Path | None:
        """Write the batch's classification file; None when no page is classified."""
        records: dict[str, dict[str, Any]] = {}
        for scan in self.store.batches.scans(batch_id):
            page = self.store.pages.get(scan.page_id)
            if page is None or not page.category:
                continue
            page_name = scan.page_id.split("/", 1)[1]
            records[page_name] = {"kind": page.category}
        if not records:
            return None
        target = BatchArtefacts(self.work_dir, batch_id).classify
        atomic_write(target, json.dumps(records, indent=1, ensure_ascii=False) + "\n")
        return target
