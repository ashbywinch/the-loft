"""B4b-ii — the page's re-read job state writes through the service.

The ported re-read scenarios: a re-read opens one running `jobs` row, its
completion closes it and its failure marks it failed; a restart demotes a
running row to failed. The compatibility exporter writes the batch's
`.jobs.json` from the latest row per page — the file the drafts payload and
the surface already poll. The suite runs on both stores (TECHSPEC/08 §19.7).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from loft.archive.compat_pages import PageCompatibility
from loft.live.page_writes import PageWrites
from loft.live.store import LiveStore
from loft.pipeline.sync import set_page_job

BATCH = "adopt-0001"
PAGE = "p1.jpg"
PAGE_ID = f"{BATCH}/{PAGE}"


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _jobs_path(work_dir: Path) -> Path:
    path = work_dir / BATCH / "ocr-guess" / ".jobs.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def test_a_start_is_one_change(store: Any) -> None:
    job = PageWrites(store).start_job(PAGE_ID, "reread", actor="p-editor")
    assert job.status == "running"
    assert job.kind == "reread"
    assert store.jobs.latest("page", PAGE_ID) == job
    assert [event["event_type"] for event in store.events_for(job.job_id, entity_kind="job")] == ["started"]


def test_a_completion_is_one_change(store: Any) -> None:
    writes = PageWrites(store)
    job = writes.start_job(PAGE_ID, "reread", actor="p-editor")
    finished = writes.finish_job(PAGE_ID, actor="p-editor")
    assert finished is not None and finished.status == "done"
    assert store.jobs.latest("page", PAGE_ID) == finished
    assert [event["event_type"] for event in store.events_for(job.job_id, entity_kind="job")] == [
        "started",
        "finished",
    ]
    # a second completion is a no-op: no second change
    assert writes.finish_job(PAGE_ID, actor="p-editor") is None
    assert len(store.events_for(job.job_id, entity_kind="job")) == 2


def test_a_failure_is_one_change(store: Any) -> None:
    writes = PageWrites(store)
    job = writes.start_job(PAGE_ID, "reread", actor="p-editor")
    failed = writes.fail_job(PAGE_ID, "the reading model was unreachable", actor="p-editor")
    assert failed is not None and failed.status == "failed"
    assert failed.last_error == "the reading model was unreachable"
    assert [event["event_type"] for event in store.events_for(job.job_id, entity_kind="job")] == [
        "started",
        "failed",
    ]


def test_the_latest_job_for_a_page_wins(store: Any) -> None:
    writes = PageWrites(store)
    first = writes.start_job(PAGE_ID, "reread", actor="p-editor")
    writes.finish_job(PAGE_ID, actor="p-editor")
    second = writes.start_job(PAGE_ID, "reread", actor="p-editor")
    assert store.jobs.latest("page", PAGE_ID) == second
    assert first.job_id != second.job_id


def test_a_restart_demotes_a_running_job(store: Any) -> None:
    job = PageWrites(store).start_job(PAGE_ID, "reread", actor="p-editor")
    demoted = PageWrites(store).demote_running(actor="review")
    assert [entry.job_id for entry in demoted] == [job.job_id]
    current = store.jobs.latest("page", PAGE_ID)
    assert current is not None and current.status == "failed"
    assert current.last_error == "server restart"


def _states(path: Path) -> dict[str, str]:
    """The file's page → state map, whatever moment each state carries."""
    return {page: entry["state"] for page, entry in json.loads(path.read_text()).items()}


def test_the_exporter_writes_the_same_jobs_file_as_the_old_writer(store: Any, tmp_path: Path) -> None:
    """The old file writer and the flipped path write the same `.jobs.json`
    STATES for the same page states.

    The moments differ by design: the exporter records the job row's
    `updated_at`, the file writer the moment it wrote. The payload compares
    that moment with the page's reading per entry, so the states are the
    contract and the stamps are each writer's own."""
    old_dir = tmp_path / "old"
    new_dir = tmp_path / "new"
    old_path = _jobs_path(old_dir)
    new_path = _jobs_path(new_dir)
    set_page_job(BATCH, PAGE, "transcribing", old_dir)
    PageWrites(store).start_job(PAGE_ID, "reread", actor="p-editor")
    assert PageCompatibility(store, new_dir).write_jobs(BATCH)
    assert _states(new_path) == _states(old_path) == {PAGE: "transcribing"}
    assert all(isinstance(entry["at"], float) for entry in json.loads(new_path.read_text()).values())

    set_page_job(BATCH, PAGE, "failed", old_dir)
    PageWrites(store).fail_job(PAGE_ID, "the re-read failed", actor="p-editor")
    assert PageCompatibility(store, new_dir).write_jobs(BATCH)
    assert _states(new_path) == _states(old_path) == {PAGE: "failed"}


def test_the_exporter_removes_the_file_when_no_job_waits(store: Any, tmp_path: Path) -> None:
    old_dir = tmp_path / "old"
    new_dir = tmp_path / "new"
    old_path = _jobs_path(old_dir)
    new_path = _jobs_path(new_dir)
    set_page_job(BATCH, PAGE, "transcribing", old_dir)
    set_page_job(BATCH, PAGE, None, old_dir)
    PageWrites(store).start_job(PAGE_ID, "reread", actor="p-editor")
    PageWrites(store).finish_job(PAGE_ID, actor="p-editor")
    assert PageCompatibility(store, new_dir).write_jobs(BATCH) == ()
    assert not old_path.exists()
    assert not new_path.exists()


def test_a_stamp_without_an_offset_is_unreadable_not_local_time() -> None:
    """Every writer stamps UTC with an offset, so an offset-less stamp is a
    corrupt record: it must not be guessed in the host's zone (a wrong age
    against the page's reading time) nor assumed to be UTC (which would hide
    the writer that produced it)."""
    from datetime import UTC, datetime

    from loft.archive.compat_pages.page_compatibility import _recorded_at

    assert _recorded_at("2026-01-01T00:00:00+00:00") == datetime(2026, 1, 1, tzinfo=UTC).timestamp()
    with mock.patch("loft.archive.compat_pages.page_compatibility.time.time", return_value=1234.5):
        assert _recorded_at("2026-01-01T00:00:00") == 1234.5  # the unreadable fallback: now
