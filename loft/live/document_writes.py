"""The documents' write surface — the grouping's plan (B6d).

TECHSPEC/08 §19.4 and REWRITE-PLAN B6d: a batch's grouping is one `Change`.
The plan is the boundary list the scorer produced; a document it still has is
superseded when its state or its pages changed, a document it no longer has is
tombstoned, and a re-run that matches the database writes nothing. The
compatibility exporter writes `boundaries.json` and the registry record after
the change, so the review hub keeps reading the file it always did.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

from loft.live.batch_row import page_id_of
from loft.live.document_row import DocumentPage, DocumentState, evidence_of
from loft.live.errors import NotFound
from loft.live.protocols import BatchStore
from loft.records.boundary import Boundary


@dataclass(frozen=True)
class DocumentDecision:
    """The review's decision on one document: the boundary it identified by its
    pages, what it became (item, text, time) and its status."""

    pages: tuple[str, ...]
    status: str
    item: Any
    text: str | None
    confirmed_at: str | None


class DocumentWrites:
    """The documents collection's grouping verb: plan, write, tombstone."""

    def __init__(self, store: BatchStore) -> None:
        self.store: BatchStore = store

    def group(self, batch_id: str, boundaries: Sequence[Boundary], *, actor: str = "pipeline") -> None:
        """Make the batch's live documents the boundaries' plan — one change."""
        planned: dict[str, tuple[DocumentState, tuple[str, ...]]] = {}
        for index, boundary in enumerate(boundaries):
            state = document_state_of(batch_id, index, boundary)
            planned[state.document_id] = (state, tuple(page_id_of(batch_id, page) for page in boundary.pages))
        current = {document.document_id: document for document in self.store.documents.for_batch(batch_id)}
        writes = {
            document_id: (state, pages)
            for document_id, (state, pages) in planned.items()
            if not self._is_current(document_id, state, pages)
        }
        removed = [document_id for document_id in current if document_id not in planned]
        if not writes and not removed:
            return
        with self.store.change(actor=actor, note=f"group {batch_id}") as change:
            for document_id, (state, pages) in sorted(writes.items()):
                base = current[document_id].version if document_id in current else None
                _ = change.documents.save(state, pages, base=base)
            for document_id in removed:
                _ = change.documents.tombstone(document_id)

    def confirm(self, batch_id: str, decision: DocumentDecision, *, actor: str = "import") -> DocumentState:
        """Record the review's decision on the document with this page set — one
        change. The item's facts become the document's (the import maps them the
        same way); the text is a content blob and a rejection clears it."""
        document = self.document_for_pages(batch_id, decision.pages)
        evidence = evidence_of(decision.item)
        state = replace(
            document,
            status=decision.status,
            item_id=decision.item.id if decision.item is not None else None,
            title=evidence.title,
            date_json=evidence.date_json,
            date=evidence.date,
            date2=evidence.date2,
            date_precision=evidence.date_precision,
            text_sha=None,
            confirmed_at=decision.confirmed_at,
        )
        with self.store.change(actor=actor, note=f"confirm {document.document_id}") as change:
            current = change.documents.require(document.document_id)
            return change.documents.save(
                state,
                tuple(page_id_of(batch_id, page) for page in decision.pages),
                base=current.version,
                text=decision.text,
            )

    def document_for_pages(self, batch_id: str, pages: Sequence[str]) -> DocumentState:
        """The live document the review's page set names — the boundary's identity."""
        wanted = [page_id_of(batch_id, page) for page in pages]
        for document in self.store.documents.for_batch(batch_id):
            linked = [page.page_id for page in self.store.documents.pages(document.document_id)]
            if linked == wanted:
                return document
        raise NotFound(f"batch {batch_id} has no document for pages {list(pages)}")

    def _is_current(self, document_id: str, state: DocumentState, pages: tuple[str, ...]) -> bool:
        """Whether the live document already says exactly this plan."""
        stored = self.store.documents.get(document_id)
        if stored is None or replace(stored, version=0) != state:
            return False
        expected = tuple(
            DocumentPage(document_id=document_id, page_id=page_id, ordinal=index) for index, page_id in enumerate(pages)
        )
        return self.store.documents.pages(document_id) == expected


def document_state_of(batch_id: str, index: int, boundary: Boundary) -> DocumentState:
    """The grouping's boundary as the document row it becomes."""
    return DocumentState(
        document_id=f"{batch_id}/doc-{index + 1}",
        item_id=boundary.item_id or None,
        batch_id=batch_id,
        doc_index=index + 1,
        title=None,
        date_json=None,
        date=None,
        date2=None,
        date_precision=None,
        status=str(boundary.status or "review"),
        greeting=boundary.greeting,
        signoff=boundary.signoff,
        text_sha=None,
        confirmed_at=boundary.confirmation.confirmed_at if boundary.confirmation else None,
    )
