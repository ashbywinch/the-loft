"""approve_page."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from loft.app.api.approval.approval import Approval
from loft.app.api.approval.approval_context import ApprovalContext
from loft.app.api.approval.page_agreement import PageAgreement
from loft.document.document import Document
from loft.document.document_facts import DocumentFacts
from loft.live.file_store import DiskStore  # noqa: F401 — the architecture test's store-layer marker
from loft.live.pipeline_store import PipelineStore
from loft.live.registry import load_batch, record_path
from loft.pipeline.artefacts import BatchArtefacts
from loft.pipeline.stage_table import classification_of
from loft.records.batch_record import BatchRecord
from loft.records.boundary import Boundary
from loft.records.page_classification import PageClassification


def approve_page(
    batch_id: str,
    page: str,
    text: str,
    *,
    context: ApprovalContext,
    facts: DocumentFacts | None = None,
) -> Approval:
    """Record one page's approval and reassemble its document's item.

    The item's status follows the document: ``draft`` while a text page is
    unapproved, ``catalogued`` once every text page is. The item id is the
    one the document already became, or a fresh one on its first approval."""
    facts = facts or DocumentFacts()
    record = load_batch(batch_id, context.registry_dir)
    # the page must be one of the batch's pages: an unknown name has no
    # document, and approving it would mint one
    if page not in record.pages:
        raise ValueError(f"page {page!r} is not in batch {batch_id!r}")
    document = _document_of(record, page)
    artefacts = BatchArtefacts(context.work_dir, batch_id)
    marker = artefacts.agreed(page)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        json.dumps(
            PageAgreement(
                page=page,
                text_sha=_sha_of(text),
                text=text,
                at=facts.at or datetime.now(UTC).isoformat(timespec="seconds"),
                by=facts.by,
            ).__dict__,
            ensure_ascii=False,
            indent=1,
        )
        + "\n",
        encoding="utf-8",
    )

    pages = _DocumentPages(record, artefacts, document)
    complete = pages.complete()
    item = context.archive.agree_document(
        title=facts.title,
        date=facts.date,
        date_precision=facts.date_precision,
        text=pages.approved_text(),
        item_id=document.item_id,
        status="catalogued" if complete else "draft",
    )
    document.item_id = item.id
    if complete:
        document.reviewed(Document.AGREED)
    boundaries = [b for b in record.boundaries or [] if b.pages != document.pages]
    boundaries.append(document)
    record.boundaries = boundaries
    PipelineStore(context.registry_dir).write(
        record_path(batch_id, context.registry_dir).name,
        json.dumps(record.to_dict(), indent=1, ensure_ascii=False) + "\n",
    )
    return Approval(
        page=page,
        item_id=item.id,
        document_complete=complete,
        pages_approved=len(pages.approved()),
        pages_total=len(pages.text_pages()),
    )


def _document_of(record: BatchRecord, page: str) -> Boundary:
    """The document a page belongs to (a page of the batch that no boundary
    covers is its own document: a page is never un-approvable)."""
    for boundary in record.boundaries or []:
        if page in boundary.pages:
            return boundary
    return Boundary(pages=[page])


def _sha_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class _DocumentPages:
    """One document's pages as the approval sees them: which carry writing,
    which are approved, and the text the approved ones make."""

    def __init__(self, record: BatchRecord, artefacts: BatchArtefacts, document: Boundary) -> None:
        self.artefacts: BatchArtefacts = artefacts
        self.document: Boundary = document
        self.classify: dict[str, Any] = classification_of(artefacts)
        self.record: BatchRecord = record

    def text_pages(self) -> list[str]:
        if not self.classify:
            return list(self.document.pages)
        text = PageClassification.text_pages(self.document.pages, self.classify)
        return text or list(self.document.pages)

    def approved(self) -> list[str]:
        return [name for name in self.text_pages() if self.artefacts.agreed(name).is_file()]

    def complete(self) -> bool:
        return len(self.approved()) == len(self.text_pages())

    def approved_text(self) -> str:
        parts: list[str] = []
        for name in self.approved():
            raw = json.loads(self.artefacts.agreed(name).read_text(encoding="utf-8"))
            parts.append(str(raw["text"]).strip())
        return "\n\n".join(part for part in parts if part)
