"""The page's stage status and document readiness over the live rows.

TECHSPEC/03 §16.14.2: a page's status is derived from its rows, never hand-set.
The file work tree derives the same ladder from its stage markers
(`BatchReadings.page_status`); this is the database's equivalent, and the one
place the review hub, the claim import and the parity gate ask it. A page past
the row check — a checked row set or a direct read — is what makes its document
transcription work; pages still waiting on the check are not.
"""

from __future__ import annotations

from loft.document.stages import PageStatus
from loft.live.protocols import BatchStore


def is_ready(status: PageStatus) -> bool:
    """Whether the page is reviewable as words: the row check is recorded
    (adjusted) or the page was read directly (printed prose / a form has no
    rows to check)."""
    return status in (PageStatus.ROWS_ADJUSTED, PageStatus.TRANSCRIPTS_PROPOSED)


def page_status(store: BatchStore, page_id: str) -> PageStatus:
    """One page's stage status, derived from its live rows.

    The correction is the row check's completion; a direct reading is the
    transcription stage's completion without a row check; a row reading is the
    page waiting on its check unless the stored stage says it never reached the
    row pipeline (an imported strip-era layout). A page with no reading keeps
    its imported/derived stage (new, classified, oriented, direct without a
    reading blob)."""
    page = store.pages.get(page_id)
    if page is None:
        return PageStatus.NEW
    try:
        stored = PageStatus.of(str(page.status))
    except ValueError:
        stored = PageStatus.NEW
    if store.pages.adjustment(page_id) is not None:
        return PageStatus.ROWS_ADJUSTED
    reading = store.pages.reading_blob(page_id)
    if reading is not None:
        if reading.is_direct() or (not reading.lines and stored is PageStatus.TRANSCRIPTS_PROPOSED):
            return PageStatus.TRANSCRIPTS_PROPOSED
        # an imported strip-era layout stays at the stage its file markers
        # reached, never promoted to rows-pending just because a layout exists
        if stored in (PageStatus.ORIENTED, PageStatus.WORDS, PageStatus.MARKS):
            return stored
        return PageStatus.ROWS_PENDING
    return stored


def document_past_row_check(store: BatchStore, document_id: str) -> bool:
    """Whether the document has any page reviewable as words (ready or partial).

    The transcription stage runs per page, so one checked (or directly read)
    page makes the document reviewable on that page; a document none of whose
    pages has passed the gate is in the hub's "Before the row check" bucket,
    never the transcription queue."""
    return any(is_ready(page_status(store, link.page_id)) for link in store.documents.pages(document_id))
