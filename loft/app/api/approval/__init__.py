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

from loft.app.api.approval.agreement_for import agreement_for
from loft.app.api.approval.approval import Approval
from loft.app.api.approval.approval_context import ApprovalContext
from loft.app.api.approval.approve_page import approve_page
from loft.app.api.approval.page_agreement import PageAgreement
from loft.document.document_facts import DocumentFacts

__all__ = ["agreement_for", "Approval", "ApprovalContext", "approve_page", "DocumentFacts", "PageAgreement"]
