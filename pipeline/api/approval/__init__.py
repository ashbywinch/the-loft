"""Per-page transcript approval: one page agreed, the document assembled.

The reviewer approves a page's text on its own — a checked page must not wait
for its neighbour. Each approval is recorded beside the page
(``ocr-guess/<page>.agreed.json``: the approved text, its sha, who and when),
and the page's DOCUMENT is (re)assembled from the approved pages only: the
archive item is minted as a ``draft`` holding what has been approved, and is
promoted to ``catalogued`` when every text page of the document is approved.
A document's item id is minted once and superseded on each later approval, so
the archive keeps its supersede history and never gets a second item."""

from __future__ import annotations

from pipeline.api.approval.agreement_for import agreement_for
from pipeline.api.approval.approval import Approval
from pipeline.api.approval.approval_context import ApprovalContext
from pipeline.api.approval.approve_page import approve_page
from pipeline.api.approval.document_facts import DocumentFacts
from pipeline.api.approval.document_of import document_of
from pipeline.api.approval.document_pages import DocumentPages
from pipeline.api.approval.page_agreement import PageAgreement
from pipeline.api.approval.sha_of import sha_of

__all__ = [
    "DocumentPages",
    "agreement_for",
    "Approval",
    "ApprovalContext",
    "approve_page",
    "DocumentFacts",
    "document_of",
    "PageAgreement",
    "sha_of",
]
