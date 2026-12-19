"""The review hub's per-batch view over the live rows (B7/C8).

One batch's review state — its page list, boundaries, pending row checks and
ready/partial documents — is the same question for the LAN hub, the read-model
release and the parity gate. This module answers it once from the store's
rows, so the local and remote surfaces cannot drift.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, cast

from loft.document.document import Document, DocumentStatus
from loft.document.stages import PageStatus
from loft.live.batch_row import BatchState
from loft.live.protocols import BatchStore
from loft.live.review_readiness import is_ready, page_status
from loft.records.boundary import Boundary
from loft.records.confirmation import Confirmation


@dataclass(frozen=True)
class BatchReview:
    """One batch's derived review state."""

    batch: BatchState
    pages: tuple[tuple[str, str], ...]
    boundaries: tuple[Boundary, ...]
    pages_pending: tuple[str, ...]
    documents_ready: tuple[int, ...]
    documents_partial: tuple[int, ...]

    @property
    def batch_id(self) -> str:
        return str(self.batch.batch_id)


def batch_reviews(store: BatchStore) -> tuple[BatchReview, ...]:
    """Every batch, newest first, with its derived review state — the one
    order the local hub and the remote release both present."""
    batches = sorted(
        store.batches.all(),
        key=lambda batch: (str(batch.arrived_at), str(batch.batch_id)),
        reverse=True,
    )
    return tuple(_batch_review(store, batch) for batch in batches)


def _batch_review(store: BatchStore, batch: BatchState) -> BatchReview:
    batch_id = str(batch.batch_id)
    pages: list[tuple[str, str]] = []
    for scan in store.batches.scans(batch_id):
        page_id = str(scan.page_id)
        name = page_id.split("/", 1)[1] if page_id.startswith(f"{batch_id}/") else page_id
        pages.append((name, str(scan.sha256)))
    documents = sorted(
        store.documents.for_batch(batch_id),
        key=lambda document: (int(document.doc_index), str(document.document_id)),
    )
    boundaries = tuple(
        document_boundary(store, document, document_page_names(store, batch_id, document)) for document in documents
    )
    pending = [name for name, _sha in pages if page_status(store, f"{batch_id}/{name}") is PageStatus.ROWS_PENDING]
    ready: list[int] = []
    partial: list[int] = []
    for index, boundary in enumerate(boundaries):
        if not boundary.pages:
            continue
        passed = sum(is_ready(page_status(store, f"{batch_id}/{page}")) for page in boundary.pages)
        if passed == len(boundary.pages):
            ready.append(index)
        elif passed:
            partial.append(index)
    return BatchReview(
        batch=batch,
        pages=tuple(pages),
        boundaries=boundaries,
        pages_pending=tuple(pending),
        documents_ready=tuple(ready),
        documents_partial=tuple(partial),
    )


def document_page_names(store: BatchStore, batch_id: str, document: Any) -> list[str]:
    pages: list[str] = []
    for link in store.documents.pages(str(document.document_id)):
        page_id = str(link.page_id)
        pages.append(page_id.split("/", 1)[1] if page_id.startswith(f"{batch_id}/") else page_id)
    return pages


def document_boundary(store: BatchStore, document: Any, pages: list[str]) -> Boundary:
    confirmation = None
    if document.confirmed_at:
        text = None
        if document.text_sha:
            text = store.content.get(document.text_sha).decode("utf-8")
        confirmation = Confirmation(
            batch_id=str(document.batch_id),
            doc_index=int(document.doc_index),
            text=text,
            confirmed_at=str(document.confirmed_at),
            title=str(document.title or ""),
            date=str(document.date or ""),
            date_precision=str(document.date_precision or ""),
        )
    status: DocumentStatus | None = None
    if document.status != Document.DRAFT:
        if document.status not in Document.STATUSES:
            raise ValueError(f"document status {document.status!r} is not one of {list(Document.STATUSES)}")
        status = cast(DocumentStatus, document.status)
    return Boundary(
        pages=pages,
        greeting=document.greeting,
        signoff=document.signoff,
        status=status,
        confirmation=confirmation,
        item_id=str(document.item_id or ""),
    )
