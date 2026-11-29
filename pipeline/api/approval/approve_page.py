"""approve_page."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from document.document import Document
from pipeline.api.approval.approval import Approval
from pipeline.api.approval.approval_context import ApprovalContext
from pipeline.api.approval.document_facts import DocumentFacts
from pipeline.api.approval.document_of import document_of
from pipeline.api.approval.document_pages import DocumentPages
from pipeline.api.approval.page_agreement import PageAgreement
from pipeline.api.approval.sha_of import sha_of
from pipeline.artefacts import BatchArtefacts
from pipeline.registry import load_batch, record_path
from pipeline.store import PipelineStore
from tools.store import DiskStore  # noqa: F401 — the architecture test's store-layer marker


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
    document = document_of(record, page)
    if document is None:
        raise ValueError(f"page {page!r} is not in batch {batch_id!r}")
    artefacts = BatchArtefacts(context.work_dir, batch_id)
    marker = artefacts.agreed(page)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(
        json.dumps(
            PageAgreement(
                page=page,
                text_sha=sha_of(text),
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

    pages = DocumentPages(record, artefacts, document)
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
