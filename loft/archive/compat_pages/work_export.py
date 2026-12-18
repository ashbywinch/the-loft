"""The work files a withdrawal touched, rewritten from the rows.

Until the read flip the review surface parses the work tree, so a withdrawal
must leave it matching the rows: the batch's `classify.json`, each touched
page's rows, words and text, the batch's `.jobs.json`, and the documents'
boundaries — `boundaries.json` and the registry record when a document moved,
the record alone when only pages did (the confirmation path's rule: the
grouping's draft file stays the grouping's).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loft.archive.compat_documents import BoundariesCompatibility
from loft.archive.compat_pages.classify_compatibility import ClassifyCompatibility
from loft.archive.compat_pages.page_compatibility import PageCompatibility
from loft.live.protocols import BatchStore
from loft.live.tables import EventsTable


@dataclass(frozen=True)
class TouchedWork:
    """The work files a target's events feed: its pages, batches and documents."""

    pages: frozenset[str]
    batches: frozenset[str]
    documents: frozenset[str]


class WorkExport:
    """Rewrite one target's work files — a change's or a release's."""

    def __init__(self, store: BatchStore, work_dir: Path, registry_dir: Path, *, events: EventsTable) -> None:
        self.events: EventsTable = events
        self.classify: ClassifyCompatibility = ClassifyCompatibility(store, work_dir)
        self.pages: PageCompatibility = PageCompatibility(store, work_dir)
        self.documents: BoundariesCompatibility = BoundariesCompatibility(store, work_dir, registry_dir)

    def write(self, *, change_id: str | None = None, release: str | None = None) -> tuple[str, ...]:
        """Rewrite every file the target's rows feed; the paths written."""
        rows = self.events.for_release(release) if release is not None else self.events.for_change(str(change_id))
        touched = _touched(rows)
        written: list[str] = []
        for batch_id in sorted(touched.batches):
            written.extend(_one(self.classify.write(batch_id)))
            written.extend(self.pages.write_jobs(batch_id))
            if batch_id in touched.documents:
                written.extend(self.documents.write(batch_id))
            else:
                self.documents.write_record(batch_id)
        for page_id in sorted(touched.pages):
            written.extend(self.pages.write(page_id))
            written.extend(self.pages.write_reading(page_id))
        return tuple(written)


def _touched(rows: Sequence[Any]) -> TouchedWork:
    """The page ids, batch ids and document batches the events name."""
    pages: set[str] = set()
    batches: set[str] = set()
    documents: set[str] = set()
    for row in rows:
        entity_id = str(row["entity_id"])
        kind = str(row["entity_kind"])
        if kind == "page":
            pages.add(entity_id)
            batches.add(entity_id.split("/", 1)[0])
        elif kind == "batch":
            batches.add(entity_id)
        elif kind == "document":
            batch_id = entity_id.split("/", 1)[0]
            batches.add(batch_id)
            documents.add(batch_id)
    return TouchedWork(pages=frozenset(pages), batches=frozenset(batches), documents=frozenset(documents))


def _one(path: Any) -> tuple[str, ...]:
    return () if path is None else (str(path),)
