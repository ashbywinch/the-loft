"""The shared page-status and document-readiness derivation over the live rows."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest

from loft.document.stages import PageStatus
from loft.live.document_row import DocumentState
from loft.live.page_row import PageState
from loft.live.review_readiness import document_past_row_check, is_ready, page_status
from loft.live.store import LiveStore
from loft.records.rows_reading import RowsReading

PAGE_ID = "b1/p1.jpg"
DOC_ID = "b1/doc-1"


@pytest.fixture
def store() -> Iterator[LiveStore]:
    live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _reading(*, direct: bool) -> RowsReading:
    return RowsReading(
        page="p1.jpg",
        width=100,
        height=200,
        lines=[
            {
                "index": 0,
                "text": "one line",
                "box": [] if direct else [1, 2, 3, 4],
                "orientation": 0,
                "box_source": "direct" if direct else "reader",
                "words": [],
            }
        ],
    )


def _page(status: str = "new") -> PageState:
    return PageState(
        page_id=PAGE_ID,
        image_asset_id=PAGE_ID,
        sha256="sha-1",
        revision=1,
        rotation=0,
        category="",
        status=status,
    )


def _save_page(store: LiveStore, status: str = "new", reading: RowsReading | None = None) -> None:
    with store.change(actor="test") as change:
        current = change.pages.get(PAGE_ID)
        page = _page(status) if current is None else replace(current, status=status)
        _ = change.pages.save(
            page,
            base=None if current is None else current.revision,
            reading=reading,
        )


def _save_document(store: LiveStore, page_ids: tuple[str, ...] = (PAGE_ID,)) -> None:
    with store.change(actor="test") as change:
        _ = change.documents.save(
            DocumentState(
                document_id=DOC_ID,
                item_id=None,
                batch_id="b1",
                doc_index=1,
                title=None,
                date_json=None,
                date=None,
                date2=None,
                date_precision=None,
                status="review",
                greeting=None,
                signoff=None,
                text_sha=None,
                confirmed_at=None,
            ),
            page_ids,
        )


def test_unknown_and_untouched_pages_report_their_stage(store: Any) -> None:
    assert page_status(store, PAGE_ID) is PageStatus.NEW
    _save_page(store, status="classified")
    assert page_status(store, PAGE_ID) is PageStatus.CLASSIFIED
    _save_page(store, status="transcripts_proposed")
    assert page_status(store, PAGE_ID) is PageStatus.TRANSCRIPTS_PROPOSED


def test_readings_derive_the_row_pipeline_status(store: Any) -> None:
    _save_page(store, status="new", reading=_reading(direct=True))
    assert page_status(store, PAGE_ID) is PageStatus.TRANSCRIPTS_PROPOSED
    assert is_ready(page_status(store, PAGE_ID))

    _save_page(store, status="rows_pending", reading=_reading(direct=False))
    assert page_status(store, PAGE_ID) is PageStatus.ROWS_PENDING
    assert not is_ready(page_status(store, PAGE_ID))


def test_an_imported_strip_layout_stays_at_its_earlier_stage(store: Any) -> None:
    _save_page(store, status="oriented", reading=_reading(direct=False))
    assert page_status(store, PAGE_ID) is PageStatus.ORIENTED


def test_a_correction_is_the_row_check_completion(store: Any) -> None:
    _save_page(store, status="rows_pending", reading=_reading(direct=False))
    with store.change(actor="review") as change:
        _ = change.pages.correct(PAGE_ID, b'{"lines": []}', adjustment_at="2026-01-01T00:00:00+00:00")
    assert page_status(store, PAGE_ID) is PageStatus.ROWS_ADJUSTED


def test_an_invalid_stored_status_fails_loudly(store: Any) -> None:
    _save_page(store, status="not-a-status")
    with pytest.raises(ValueError, match="no page status named"):
        page_status(store, PAGE_ID)


def test_a_document_is_past_the_row_check_only_with_a_ready_page(store: Any) -> None:
    _save_page(store, status="rows_pending", reading=_reading(direct=False))
    _save_document(store)
    assert document_past_row_check(store, DOC_ID) is False

    with store.change(actor="review") as change:
        _ = change.pages.correct(PAGE_ID, b'{"lines": []}', adjustment_at="2026-01-01T00:00:00+00:00")
    assert document_past_row_check(store, DOC_ID) is True


def test_a_direct_read_page_is_past_the_check_without_a_correction(store: Any) -> None:
    _save_page(store, status="new", reading=_reading(direct=True))
    _save_document(store)
    assert document_past_row_check(store, DOC_ID) is True
