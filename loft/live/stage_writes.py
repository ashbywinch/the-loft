"""The pipeline stages' live write surface — classify and orient (B6a-ii).

TECHSPEC/08 §19.4 and REWRITE-PLAN B6a: the classifier's category and the
orient pass's rotation are written through the service, and the compatibility
exporter writes `classify.json` so the readers that still parse the work tree
see no difference. The facade is what the worker binds: one object for the two
stages that run before the read, so the chain never handles the store itself.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from loft.live.batch_row import page_id_of
from loft.live.compat_documents import BoundariesCompatibility
from loft.live.compat_pages import ClassifyCompatibility, PageCompatibility
from loft.live.document_writes import DocumentWrites
from loft.live.page_writes import PageWrites
from loft.live.protocols import BatchStore
from pipeline.artefacts import BatchArtefacts
from pipeline.boundary import Boundary
from pipeline.page_classification import PageClassification
from pipeline.registry import list_batches
from pipeline.rows_reading import RowsReading


class StageWrites:
    """Classify, orient and read through the service; grouping too."""

    def __init__(self, store: BatchStore, work_dir: Path, registry_dir: Path) -> None:
        self.store: BatchStore = store
        self.work_dir: Path = work_dir
        self.registry_dir: Path = registry_dir
        self.pages: PageWrites = PageWrites(store)
        self.documents: DocumentWrites = DocumentWrites(store)
        self.classify_file: ClassifyCompatibility = ClassifyCompatibility(store, work_dir)
        self.reading_file: PageCompatibility = PageCompatibility(store, work_dir)
        self.boundaries_file: BoundariesCompatibility = BoundariesCompatibility(store, work_dir, registry_dir)

    def categories(self, batch_id: str) -> dict[str, str]:
        """The categories the pages already carry, keyed by page name."""
        found: dict[str, str] = {}
        for scan in self.store.batches.scans(batch_id):
            page = self.store.pages.get(scan.page_id)
            if page is not None and page.category:
                found[scan.page_id.split("/", 1)[1]] = page.category
        return found

    # lucidlint: ignore record-shape the classification wire; PageClassification is the record
    def classify(self, batch_id: str, categories: Mapping[str, str], *, actor: str = "pipeline") -> dict[str, Any]:
        """Write the categories and export the file; returns the file's map."""
        self.pages.classify({page_id_of(batch_id, name): kind for name, kind in categories.items()}, actor=actor)
        path = self.classify_file.write(batch_id)
        if path is None:
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    def orient(self, batch_id: str, rotations: Mapping[str, int], *, actor: str = "pipeline") -> None:
        """Record the pages' upright orientation — one change."""
        self.pages.orient({page_id_of(batch_id, name): degrees for name, degrees in rotations.items()}, actor=actor)

    def read(self, batch_id: str, page: str, reading: RowsReading, *, actor: str = "pipeline") -> None:
        """Record one page's reading and write its three work files."""
        page_id = page_id_of(batch_id, page)
        self.pages.read(page_id, reading, actor=actor)
        _ = self.reading_file.write_reading(page_id)

    def direct(self, batch_id: str, page: str, reading: RowsReading, *, kind: str, actor: str = "pipeline") -> None:
        """Record a direct read (printed or structured) and export its files."""
        page_id = page_id_of(batch_id, page)
        self.pages.read(page_id, reading, actor=actor)
        _ = self.reading_file.write_direct(page_id, kind)

    def group(self, batch_id: str, boundaries: Sequence[Boundary], *, actor: str = "pipeline") -> None:
        """Write the grouping's documents and export the boundaries they make."""
        self.documents.group(batch_id, boundaries, actor=actor)
        _ = self.boundaries_file.write(batch_id)


def import_classes(store: BatchStore, work_dir: Path, registry_dir: Path) -> tuple[str, ...]:
    """The flip's opening import: every batch's `classify.json` into the pages
    the database has no category for; the ids it filled.

    The import never regresses a newer database category: it fills only what is
    empty, so a batch classified after the flip is left alone. An unreadable
    file is the stage's to rewrite (the gap check treats it as absent), not an
    import failure."""
    stages = StageWrites(store, work_dir, registry_dir)
    filled: list[str] = []
    for record in list_batches(registry_dir):
        path = BatchArtefacts(work_dir, record.batch_id).classify
        if not path.is_file():
            continue
        try:
            entries = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        existing = stages.categories(record.batch_id)
        missing = {
            name: PageClassification.category_of(entry)
            for name, entry in entries.items()
            if name not in existing and isinstance(entry, dict)
        }
        if missing:
            _ = stages.classify(record.batch_id, missing)
            filled.append(record.batch_id)
    return tuple(filled)
