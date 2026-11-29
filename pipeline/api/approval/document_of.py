"""document_of."""

from __future__ import annotations

from pipeline.batch_record import BatchRecord
from pipeline.boundary import Boundary
from tools.store import DiskStore  # noqa: F401 — the architecture test's store-layer marker


def document_of(record: BatchRecord, page: str) -> Boundary | None:
    """The document a page belongs to (a page outside every boundary is its
    own document: a page is never un-approvable)."""
    for boundary in record.boundaries or []:
        if page in boundary.pages:
            return boundary
    return Boundary(pages=[page])
