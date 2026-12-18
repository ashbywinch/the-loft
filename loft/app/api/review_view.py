"""The review surface's reads over the live store (C8).

The batches list and the drafts payload used to parse the registry and the work
tree. With the live store bound those reads come from the rows instead: the
batch/scans/pages, the documents, the readings and their words, the reviewer's
corrections, and the page-job rows. The file-archive fallback stays in
`pipeline.api.sync` until the rollback path retires (E2).
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, cast

from loft.archive.compat_pages.adjusted_rows import adjusted_rows
from loft.document.document import Document, DocumentStatus
from loft.document.page_size import PageSize
from loft.document.rows.render import row_tints
from loft.document.rows.rows import Rows
from loft.document.stages import PageStatus
from loft.live.errors import NotFound
from loft.live.protocols import BatchStore
from loft.pipeline.sync import safe_page_name
from loft.records.boundary import Boundary
from loft.records.confirmation import Confirmation
from loft.records.page_text import text_of_lines


class ReviewView:
    """One live store's batches list and drafts payload, in the wire shapes
    the review surface reads."""

    def __init__(self, store: BatchStore) -> None:
        self.store: BatchStore = store

    def label(self, batch_id: str) -> str:
        """The batch's label, or an error the route answers 400."""
        batch = self.store.batches.get(batch_id)
        if batch is None:
            raise ValueError(f"no batch {batch_id!r}")
        return str(batch.label)

    def page_status(self, batch_id: str, page: str) -> PageStatus:
        """The page's stage status, derived from its rows (the same rule the
        work tree's `BatchReadings.page_status` uses)."""
        page_id = f"{batch_id}/{page}"
        reading_state = self.store.pages.reading(page_id)
        if reading_state is not None:
            if self.store.pages.adjustment(page_id) is not None:
                return PageStatus.ROWS_ADJUSTED
            reading = self.store.pages.reading_blob(page_id)
            if reading is not None and reading.is_direct():
                return PageStatus.TRANSCRIPTS_PROPOSED
            return PageStatus.ROWS_PENDING
        page_state = self.store.pages.get(page_id)
        if page_state is not None and page_state.category:
            return PageStatus.CLASSIFIED
        return PageStatus.NEW

    def processing(self, batch_id: str) -> dict[str, str]:
        """The pages whose re-read is running or last failed, keyed by page
        name; a job older than the page's current reading no longer speaks
        about its text."""
        states: dict[str, str] = {}
        for job in self.store.jobs.latest_for_batch(batch_id):
            page_name = job.entity_id.split("/", 1)[1] if "/" in job.entity_id else job.entity_id
            if job.status in ("pending", "running"):
                state = "transcribing"
            elif job.status == "failed":
                state = "failed"
            else:
                continue
            reading_state = self.store.pages.reading(job.entity_id)
            if reading_state is not None and job.event_seq < reading_state.event_seq:
                continue
            states[page_name] = state
        return states

    # lucidlint: ignore record-shape the batches wire; BatchRecord.to_dict is the contract
    def batches(self) -> list[dict[str, Any]]:
        """Every adopted batch, newest first, with its derived review state."""
        rows: list[dict[str, Any]] = []
        ordered = sorted(self.store.batches.all(), key=lambda batch: str(batch.batch_id))
        for batch in sorted(ordered, key=lambda batch: str(batch.arrived_at), reverse=True):
            batch_id = str(batch.batch_id)
            scans = self.store.batches.scans(batch_id)
            pages = {scan.page_id.split("/", 1)[1]: str(scan.sha256) for scan in scans}
            documents = self._documents(batch_id)
            boundaries = [
                self._boundary(document, self._pages_of(batch_id, document)).to_dict() for document in documents
            ]
            # lucidlint: ignore record-shape the batches wire; BatchRecord.to_dict is the contract
            record: dict[str, Any] = {
                "batch_id": batch_id,
                "path": str(batch.path),
                "label": str(batch.label),
                "source": str(batch.source),
                "status": str(batch.status),
                "arrived_at": str(batch.arrived_at),
                "started_at": str(batch.started_at),
                "started_pid": int(batch.started_pid),
                "started_host": str(batch.started_host),
                "pages": pages,
                "fingerprint": [str(sha) for sha in batch.fingerprint],
                "boundaries": boundaries or None,
            }
            if batch.content_changed:
                record["content_changed"] = True
            record["pages_pending"] = [
                page for page in pages if self.page_status(batch_id, page) is PageStatus.ROWS_PENDING
            ]
            ready: list[int] = []
            partial: list[int] = []
            for index, boundary in enumerate(boundaries):
                boundary_pages = [str(page) for page in boundary.get("pages") or []]
                if not boundary_pages:
                    continue
                passed = sum(
                    self.page_status(batch_id, page) in (PageStatus.ROWS_ADJUSTED, PageStatus.TRANSCRIPTS_PROPOSED)
                    for page in boundary_pages
                )
                if passed == len(boundary_pages):
                    ready.append(index)
                elif passed:
                    partial.append(index)
            record["documents_ready"] = ready
            record["documents_partial"] = partial
            rows.append(record)
        return rows

    # lucidlint: ignore record-shape the drafts wire; draft_payloads' payload is the contract
    def draft_payloads(self, batch_id: str) -> list[dict[str, Any]]:
        """The machine drafts the review surface reads, from the live rows."""
        if self.store.batches.get(batch_id) is None:
            raise ValueError(f"no batch {batch_id!r}")
        drafts: list[dict[str, Any]] = []
        for document in self._documents(batch_id):
            pages = self._pages_of(batch_id, document)
            for page in pages:
                if not safe_page_name(page):
                    raise ValueError(f"unsafe page name in boundaries: {page!r}")
            texts: dict[str, str] = {}
            layouts: dict[str, Any] = {}
            orientations: dict[str, list[int]] = {}
            row_adjustments: dict[str, Any] = {}
            adjusted: dict[str, Any] = {}
            tints: dict[str, list[dict[str, Any]]] = {}
            for page in pages:
                page_id = f"{batch_id}/{page}"
                reading = self.store.pages.reading_blob(page_id)
                if reading is None:
                    continue
                texts[page] = text_of_lines(reading.lines)
                layout = replace(reading, page=page, words=()).to_dict()
                layouts[page] = layout
                orientations[page] = sorted({int(line.get("orientation", 0)) for line in layout.get("lines", [])})
                corrected_rows = None
                adjustment = self.store.pages.adjustment(page_id)
                if adjustment is not None:
                    blob = self.store.content.get(adjustment.sha256)
                    if blob is None:
                        raise NotFound(f"no correction blob {adjustment.sha256} for page {page}")
                    drawn_text = blob.decode("utf-8")
                    row_adjustments[page] = json.loads(drawn_text)
                    if reading.words:
                        corrected_rows = adjusted_rows(reading, drawn_text)
                        adjusted[page] = Rows.to_dict(corrected_rows)
                if corrected_rows is not None:
                    tints[page] = [tint.to_dict() for tint in row_tints(corrected_rows)]
                elif reading.words:
                    rows = Rows.from_words(list(reading.words), PageSize(reading.width, reading.height)).rows()
                    tints[page] = [tint.to_dict() for tint in row_tints(rows)]
                else:
                    tints[page] = []
            boundary = self._boundary(document, pages)
            drafts.append(
                {
                    "batch_id": batch_id,
                    "pages": pages,
                    "texts": texts,
                    "layouts": layouts,
                    "layout_errors": {},
                    "orientations": orientations,
                    "row_adjustments": row_adjustments,
                    "adjusted_rows": adjusted,
                    "tints": tints,
                    **boundary.to_dict(),
                }
            )
        return drafts

    # lucidlint: ignore record-shape the drafts summary wire; BatchDraftsAnswer documents is the contract
    def documents(self, batch_id: str, reviewer: str | None) -> list[dict[str, Any]]:
        """The review's per-document drafts: only text documents and their
        TEXT pages, ready flags from the rows, and the reviewer's ticks plus
        the page's insertion links."""
        documents: list[dict[str, Any]] = []
        for document in self.draft_payloads(batch_id):
            texts = document.get("texts") or {}
            if not texts:
                continue
            text_pages = [p for p in document.get("pages", []) if p in texts]
            pages_ready = [
                p
                for p in text_pages
                if self.page_status(batch_id, p) in (PageStatus.ROWS_ADJUSTED, PageStatus.TRANSCRIPTS_PROPOSED)
            ]
            ticks: dict[str, dict[str, str]] = {}
            links: dict[str, list[dict[str, Any]]] = {}
            for page in text_pages:
                page_id = f"{batch_id}/{page}"
                ticks[page] = {
                    str(check.ordinal): check.state
                    for check in self.store.pages.checks(page_id)
                    if check.reviewer_person_id == reviewer
                }
                links[page] = [link.to_dict() for link in self.store.pages.links(page_id)]
            documents.append(
                {
                    **document,
                    "pages": text_pages,
                    "status": document.get("status") or Document.DRAFT,
                    "pages_ready": pages_ready,
                    "ready": bool(text_pages) and len(pages_ready) == len(text_pages),
                    "ticks": ticks,
                    "links": links,
                }
            )
        return documents

    def _documents(self, batch_id: str) -> tuple[Any, ...]:
        return tuple(self.store.documents.for_batch(batch_id))

    def _pages_of(self, batch_id: str, document: Any) -> list[str]:
        pages: list[str] = []
        for link in self.store.documents.pages(str(document.document_id)):
            page_id = str(link.page_id)
            pages.append(page_id.split("/", 1)[1] if page_id.startswith(f"{batch_id}/") else page_id)
        return pages

    def _boundary(self, document: Any, pages: list[str]) -> Boundary:
        confirmation = None
        if document.confirmed_at:
            text = None
            if document.text_sha:
                text = self.store.content.get(document.text_sha).decode("utf-8")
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
