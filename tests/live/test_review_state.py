"""C5e-v — the reviewer's own state is the page's: ticks and insertion links.

The page event carries the reviewers' ticks and the insertion links, the page
projection keeps them in `row_checks` and `page_row_links`, and a rebuild
replays them with the rest of the page (TECHSPEC/05 §18.4). Two reviewers on
one page keep their own ticks.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from loft.live.page_row import PageState, RowCheck, RowLink
from loft.live.store import LiveStore
from loft.records.rows_reading import RowsReading

BATCH = "adopt-0001"
PAGE = "p1.jpg"
PAGE_ID = f"{BATCH}/{PAGE}"
AT = "2026-01-01T00:00:00+00:00"


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _reading() -> RowsReading:
    return RowsReading.from_dict(
        {
            "page": PAGE,
            "width": 600,
            "height": 1600,
            "rotation": 0,
            "revision": 1,
            "lines": [{"index": 0, "text": "one two", "box": [50, 400, 550, 500], "words": []}],
            "words": [
                {"x0": 60, "y0": 420, "x1": 160, "y1": 470, "line": 0, "baseline": 470, "waistline": 420},
                {"x0": 200, "y0": 420, "x1": 300, "y1": 470, "line": 0, "baseline": 470, "waistline": 420},
            ],
        }
    )


def _seed(store: Any) -> None:
    with store.change(actor="import") as change:
        change.pages.save(
            PageState(
                page_id=PAGE_ID,
                image_asset_id=PAGE_ID,
                sha256="hash-1",
                revision=1,
                rotation=0,
                category="writing",
                status="rows_pending",
            ),
            reading=_reading(),
        )


def _check(ordinal: int, reviewer: str, state: str = "checked") -> RowCheck:
    return RowCheck(page_id=PAGE_ID, ordinal=ordinal, reviewer_person_id=reviewer, state=state, at=AT)


def _link(insertion: int, target: int | None, offset: int | None, state: str = "confirmed") -> RowLink:
    return RowLink(
        page_id=PAGE_ID,
        insertion_row=insertion,
        target_row=target,
        char_offset=offset,
        state=state,
    )


def _checks(store: Any) -> list[tuple[int, str, str]]:
    return [(check.ordinal, check.reviewer_person_id, check.state) for check in store.pages.checks(PAGE_ID)]


def _links(store: Any) -> list[tuple[int, int | None, int | None, str]]:
    return [(link.insertion_row, link.target_row, link.char_offset, link.state) for link in store.pages.links(PAGE_ID)]


def test_a_tick_and_an_insertion_link_survive_a_rebuild(store: Any) -> None:
    _seed(store)
    reading_before = store.pages.reading(PAGE_ID)
    rows_before = store.pages.rows(PAGE_ID)
    with store.change(actor="p-aria") as change:
        change.pages.set_checks(PAGE_ID, (_check(0, "p-aria"),))
    with store.change(actor="p-aria") as change:
        change.pages.set_links(PAGE_ID, (_link(0, 1, 4),))

    assert _checks(store) == [(0, "p-aria", "checked")]
    assert _links(store) == [(0, 1, 4, "confirmed")]
    # a tick or placement write never re-derives the row set: the live page
    # still holds its reading and rows before any rebuild runs
    assert store.pages.reading(PAGE_ID) == reading_before
    assert store.pages.rows(PAGE_ID) == rows_before

    store.rebuild_all()

    assert _checks(store) == [(0, "p-aria", "checked")]
    assert _links(store) == [(0, 1, 4, "confirmed")]
    assert store.verify_chain() == ()


def test_two_reviewers_keep_their_own_ticks(store: Any) -> None:
    _seed(store)
    with store.change(actor="p-aria") as change:
        change.pages.set_checks(PAGE_ID, (_check(0, "p-aria", "checked"), _check(0, "p-meg", "unchecked")))

    store.rebuild_all()

    assert sorted(_checks(store)) == [(0, "p-aria", "checked"), (0, "p-meg", "unchecked")]


def test_a_status_only_save_keeps_the_ticks_and_links(store: Any) -> None:
    _seed(store)
    with store.change(actor="p-aria") as change:
        change.pages.set_checks(PAGE_ID, (_check(0, "p-aria"),))
        change.pages.set_links(PAGE_ID, (_link(0, 1, 4),))
    page = store.pages.require(PAGE_ID)
    with store.change(actor="pipeline") as change:
        change.pages.save(replace(page, category="form"), base=page.revision)

    store.rebuild_all()

    assert _checks(store) == [(0, "p-aria", "checked")]
    assert _links(store) == [(0, 1, 4, "confirmed")]


def test_a_restart_clears_the_ticks_and_links(store: Any) -> None:
    _seed(store)
    with store.change(actor="p-aria") as change:
        change.pages.set_checks(PAGE_ID, (_check(0, "p-aria"),))
        change.pages.set_links(PAGE_ID, (_link(0, 1, 4),))
    with store.change(actor="pipeline") as change:
        change.pages.restart_stages(PAGE_ID)

    assert _checks(store) == [] and _links(store) == []

    store.rebuild_all()

    assert _checks(store) == [] and _links(store) == []


def test_a_correction_keeps_the_ticks_and_links(store: Any) -> None:
    _seed(store)
    with store.change(actor="p-aria") as change:
        change.pages.set_checks(PAGE_ID, (_check(0, "p-aria"),))
        change.pages.set_links(PAGE_ID, (_link(0, 1, 4),))
    with store.change(actor="p-editor") as change:
        change.pages.correct(PAGE_ID, b'{"lines": []}', adjustment_at=AT)

    store.rebuild_all()

    assert _checks(store) == [(0, "p-aria", "checked")]
    assert _links(store) == [(0, 1, 4, "confirmed")]
