"""D8 — the laptop applies a queued remote re-read through the write seam.

The Worker's `page.reread` command carries the drawn lines and the VLM's
per-row texts. The laptop rebuilds the corrected rows with the domain
`Rows.adjust` over its own words, re-validates the text coverage, and writes
the correction blob and the new reading in one base-guarded change. A stale
command parks and leaves a newer human correction untouched."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.document.rows.rows import Rows
from loft.live.outbox import CommandRequest
from loft.live.page_row import PageState
from loft.live.store import LiveStore
from loft.records.rows_reading import RowsReading

PARITY = json.loads((Path(__file__).parent.parent / "fixtures" / "row-adjust-parity.json").read_text(encoding="utf-8"))
PAGE_ID = "b1/p1.jpg"
TEXTS = {"1": "one two", "2": "three four", "3": "five six", "4": "seven"}


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _reading(words: list[dict[str, Any]] | None = None) -> RowsReading:
    return RowsReading.from_dict(
        {
            "page": "p1.jpg",
            "width": PARITY["page_size"]["width"],
            "height": PARITY["page_size"]["height"],
            "rotation": 0,
            "revision": 1,
            "lines": [
                {
                    "index": 0,
                    "text": "draft",
                    "box": [100, 100, 400, 130],
                    "orientation": 0,
                    "box_source": "reader",
                    "words": [],
                    "kind": "body",
                }
            ],
            "words": PARITY["words"] if words is None else words,
        }
    )


def _seed(store: Any, *, words: list[dict[str, Any]] | None = None) -> None:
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
            reading=_reading(words),
        )


def _command(
    command_id: str,
    kind: str,
    payload: dict[str, Any],
    *,
    base_version: int | None,
) -> CommandRequest:
    return CommandRequest(
        command_id=command_id,
        actor="p-aria",
        kind=kind,
        target_id=PAGE_ID,
        payload=payload,
        base_version=base_version,
    )


def _reread(command_id: str, *, base_version: int | None) -> CommandRequest:
    return _command(
        command_id,
        "page.reread",
        {"lines": PARITY["lines"], "texts": TEXTS},
        base_version=base_version,
    )


def test_a_remote_reread_revalidates_the_rows_and_applies_reading_and_correction(store: Any) -> None:
    _seed(store)
    ticks = store.apply_command(
        _command("cmd-ticks", "page.ticks", {"ticks": [{"ordinal": 1, "checked": True}]}, base_version=1)
    )
    assert ticks.outcome == "applied"

    outcome = store.apply_command(_reread("cmd-reread", base_version=2))

    assert outcome.outcome == "applied"
    page = store.pages.require(PAGE_ID)
    assert page.revision == 3
    reading = store.pages.reading_blob(PAGE_ID)
    assert reading is not None
    expected_rows = Rows.from_dict(PARITY["rows"])
    assert [line["text"] for line in reading.lines] == [TEXTS[str(row.number)] for row in expected_rows]
    assert [line["box"] for line in reading.lines] == [
        [row.band.x0, row.band.y0, row.band.x1, row.band.y1] for row in expected_rows
    ]
    assert all(line["box_source"] == "rows-adjusted" for line in reading.lines)
    assert all(line["kind"] == "body" for line in reading.lines)
    assert len(reading.words) == len(PARITY["words"])

    adjustment = store.pages.adjustment(PAGE_ID)
    assert adjustment is not None
    expected_blob = (json.dumps({"lines": PARITY["lines"]}, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    assert store.content.get(adjustment.sha256) == expected_blob
    assert reading.corrected == hashlib.sha256(expected_blob).hexdigest()
    assert adjustment.sha256 == reading.corrected

    rows = store.pages.rows(PAGE_ID)
    assert [row.text for row in rows] == [TEXTS[str(row.number)] for row in expected_rows]
    assert all(row.source == "human" for row in rows)
    assert [json.loads(row.box) for row in rows] == [
        [row.band.x0, row.band.y0, row.band.x1, row.band.y1] for row in expected_rows
    ]
    assert [(check.ordinal, check.state) for check in store.pages.checks(PAGE_ID)] == [(1, "checked")]

    replay = store.apply_command(_reread("cmd-reread", base_version=2))
    assert replay.outcome == "applied"
    assert store.pages.require(PAGE_ID).revision == 3
    applied = [
        event for event in store.events_for("cmd-reread", entity_kind="command") if event["event_type"] == "applied"
    ]
    assert len(applied) == 1


def test_a_stale_remote_reread_parks_and_keeps_the_human_row_correction(store: Any) -> None:
    _seed(store)
    human = store.apply_command(
        _command("cmd-human-edit", "page.row_texts", {"texts": {"1": "the reviewer's words"}}, base_version=1)
    )
    assert human.outcome == "applied"
    human_lines = [[[0.1, 0.15], [0.35, 0.15]]]
    drawn = store.apply_command(_command("cmd-human-lines", "page.correction", {"lines": human_lines}, base_version=2))
    assert drawn.outcome == "applied"
    human_adjustment = store.pages.adjustment(PAGE_ID)
    assert human_adjustment is not None

    stale = store.apply_command(_reread("cmd-stale-reread", base_version=1))

    assert stale.outcome == "parked"
    assert "stale version 1" in stale.reason
    page = store.pages.require(PAGE_ID)
    assert page.revision == 3
    reading = store.pages.reading_blob(PAGE_ID)
    assert reading is not None and reading.lines[0]["text"] == "the reviewer's words"
    assert store.pages.adjustment(PAGE_ID).sha256 == human_adjustment.sha256
    assert store.pages.rows(PAGE_ID)[0].text == "the reviewer's words"
    parked = store.commands.get("cmd-stale-reread")
    assert parked is not None and parked.outcome == "parked"


def test_a_remote_reread_rejects_missing_or_extra_row_texts_and_leaves_the_page(store: Any) -> None:
    _seed(store)
    incomplete = dict(TEXTS)
    del incomplete["4"]
    missing = store.apply_command(
        _command(
            "cmd-missing-text",
            "page.reread",
            {"lines": PARITY["lines"], "texts": incomplete},
            base_version=1,
        )
    )
    assert missing.outcome == "rejected"
    assert "rows 1..4" in missing.reason
    extra = store.apply_command(
        _command(
            "cmd-extra-text",
            "page.reread",
            {"lines": PARITY["lines"], "texts": {**TEXTS, "5": "extra"}},
            base_version=1,
        )
    )
    assert extra.outcome == "rejected"
    empty = store.apply_command(_command("cmd-empty-lines", "page.reread", {"lines": [], "texts": {}}, base_version=1))
    assert empty.outcome == "rejected"
    page = store.pages.require(PAGE_ID)
    assert page.revision == 1
    reading = store.pages.reading_blob(PAGE_ID)
    assert reading is not None and reading.lines[0]["text"] == "draft"
    assert store.pages.adjustment(PAGE_ID) is None


def test_a_remote_reread_without_words_parks(store: Any) -> None:
    _seed(store, words=[])

    outcome = store.apply_command(_reread("cmd-no-words", base_version=1))

    assert outcome.outcome == "parked"
    assert "no words" in outcome.reason
    assert store.pages.require(PAGE_ID).revision == 1


def test_a_remote_reread_for_a_missing_page_parks(store: Any) -> None:
    outcome = store.apply_command(
        CommandRequest(
            command_id="cmd-missing-page",
            actor="p-aria",
            kind="page.reread",
            target_id="b1/missing.jpg",
            payload={"lines": PARITY["lines"], "texts": TEXTS},
            base_version=1,
        )
    )
    assert outcome.outcome == "parked"
    assert "missing.jpg" in outcome.reason


def test_an_applied_reread_command_is_a_no_op_on_retry_and_rebuilds(store: Any) -> None:
    _seed(store)
    request = _reread("cmd-retry", base_version=1)
    first = store.apply_command(request)
    second = store.apply_command(request)
    assert (first.outcome, second.outcome) == ("applied", "applied")
    assert store.pages.require(PAGE_ID).revision == 2
    assert len(store.events_for(PAGE_ID, entity_kind="page")) == 2
    # The row check survives rebuild from the event log.
    store.rebuild_all()
    assert store.pages.reading_blob(PAGE_ID).corrected == store.pages.reading(PAGE_ID).corrected_sha
    assert store.pages.adjustment(PAGE_ID) is not None
    assert all(row.source == "human" for row in store.pages.rows(PAGE_ID))
