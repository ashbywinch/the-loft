"""The pipeline stages' live surface — their rows and their writes.

TECHSPEC/08 §19.4 and REWRITE-PLAN B6/B8: a stage's completion is its row, and
the stage writes through the service; the compatibility exporters write the work
files so the readers that still parse the tree see no difference. The facade is
what the worker binds: one object for the stages, so the chain and the stage
table never handle the store itself. B8 adds the read side — the categories,
rotations, readings, corrections, page text and grouping the gap checks plan
from.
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
from pipeline.rows_reading import Correction, RowsReading


class StageWrites:
    """Classify, orient and read through the service; grouping too.

    The reads are the live rows as the stages' gap checks see them; the writes
    are the stages' one change each plus the compatibility export."""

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

    def rotations(self, batch_id: str) -> dict[str, int]:
        """The rotations the pages carry, keyed by page name (0 is a rotation
        the adoption recorded — the orient stage's derivative is its own gap)."""
        found: dict[str, int] = {}
        for scan in self.store.batches.scans(batch_id):
            page = self.store.pages.get(scan.page_id)
            if page is not None:
                found[scan.page_id.split("/", 1)[1]] = page.rotation
        return found

    def reading(self, batch_id: str, page: str) -> RowsReading | None:
        """The page's stored reading, words included — its `readings` blob."""
        return self.store.pages.reading_blob(page_id_of(batch_id, page))

    def correction(self, batch_id: str, page: str) -> Correction | None:
        """The reviewer's drawn lines: the blob and the sha a reading built
        from them carries in `corrected`."""
        adjustment = self.store.pages.adjustment(page_id_of(batch_id, page))
        if adjustment is None:
            return None
        return Correction(adjustment.sha256, self.store.content.get(adjustment.sha256))

    def page_text(self, batch_id: str, page: str) -> str | None:
        """The page's text as its reading's lines hold it, blank lines kept —
        a direct read's paragraphs are content. None while the page is unread."""
        reading = self.reading(batch_id, page)
        if reading is None:
            return None
        return "\n".join(str(line.get("text", "")) for line in reading.lines)

    def grouped(self, batch_id: str) -> bool:
        """Whether the batch has live documents (a grouped pile)."""
        return bool(self.store.documents.for_batch(batch_id))

    def has_direct_read(self, batch_id: str, page: str) -> bool:
        """Whether the page was read in one call (printed prose or a form) —
        the reading's own provenance, not a work marker."""
        reading = self.reading(batch_id, page)
        return reading is not None and reading.is_direct()

    def restart(self, batch_id: str, *, actor: str = "pipeline") -> None:
        """Restart a content-changed pile's stages from its new images.

        One change: every page that carries stage state loses its category,
        rotation, reading and correction, and the batch's draft documents are
        tombstoned, so every stage re-runs from the image. A confirmed document
        stays (the reviewer's decision is not the grouping's to erase); the
        caller removes the exports and derivatives. A second restart has
        nothing left to clear and writes nothing."""
        page_ids = [scan.page_id for scan in self.store.batches.scans(batch_id)]
        restarts = [page_id for page_id in page_ids if self._has_stage_state(page_id)]
        # a confirmed document is the reviewer's decision, never the grouping's
        # to erase — the same rule the record's content change follows
        documents = [
            document.document_id
            for document in self.store.documents.for_batch(batch_id)
            if document.status != "confirmed"
        ]
        if not restarts and not documents:
            return
        with self.store.change(actor=actor, note=f"restart stages {batch_id}") as change:
            for page_id in restarts:
                _ = change.pages.restart(page_id)
            for document_id in documents:
                _ = change.documents.tombstone(document_id)

    def _has_stage_state(self, page_id: str) -> bool:
        """Whether a stage has written anything for the page (the only pages a
        restart has to clear)."""
        page = self.store.pages.get(page_id)
        if page is None:
            return False
        return (
            bool(page.category)
            or page.rotation != 0
            or self.store.pages.reading(page_id) is not None
            or self.store.pages.adjustment(page_id) is not None
        )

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
