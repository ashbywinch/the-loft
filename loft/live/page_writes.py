"""The page work write surface — the reviewer's row correction (B4a).

TECHSPEC/08 §19.4 and REWRITE-PLAN B4a: the drawn row lines are one `Change`.
The correction is a blob (`row_adjustments`), and the page's rows derive from
the reading plus that blob — the write records what the reviewer drew and
never rebuilds the rows, so a re-read's newer rows are not silently replaced
by an older correction (TECHSPEC/05 §18.4). The page's revision advances, the
optimistic token the review's other writes check against.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

from loft.live.job_row import JobState
from loft.live.page_row import PageState
from loft.live.protocols import PageStore
from pipeline.rows_reading import RowsReading


class PageWrites:
    """The page's write surface: the review's row correction and the
    reviewer's rotation, one change each."""

    def __init__(self, store: PageStore) -> None:
        self.store: PageStore = store

    def correct_rows(self, page_id: str, adjustments: bytes, *, actor: str) -> PageState:
        """Record the reviewer's drawn lines as the page's current correction."""
        with self.store.change(actor=actor, note=f"correct rows {page_id}") as change:
            return change.pages.correct(page_id, adjustments, adjustment_at=datetime.now(UTC).isoformat())

    def rotate(self, page_id: str, rotation: int, reading: RowsReading, *, actor: str) -> PageState:
        """Apply the reviewer's rotation: the page's applied orientation and
        the remapped reading in one change. A rotation already applied is a
        no-op — the route's desired angle is absolute, so a duplicate delivery
        cannot turn the page again."""
        with self.store.change(actor=actor, note=f"rotate {page_id}") as change:
            current = change.pages.require(page_id)
            if current.rotation == rotation:
                return current
            return change.pages.save(replace(current, rotation=rotation), reading=reading, base=current.revision)

    def start_job(self, page_id: str, kind: str, *, actor: str) -> JobState:
        """Open one running job for the page — one change."""
        with self.store.change(actor=actor, note=f"start {kind} {page_id}") as change:
            return change.jobs.start(kind=kind, entity_kind="page", entity_id=page_id)

    def finish_job(self, page_id: str, *, actor: str) -> JobState | None:
        """Close the page's running job as done — one change. No running job
        is a no-op (a duplicate completion writes nothing)."""
        current = self.store.jobs.latest("page", page_id)
        if current is None or current.status != "running":
            return None
        with self.store.change(actor=actor, note=f"finish job {page_id}") as change:
            return change.jobs.finish(current.job_id)

    def fail_job(self, page_id: str, error: str, *, actor: str) -> JobState | None:
        """Close the page's running job as failed — one change."""
        current = self.store.jobs.latest("page", page_id)
        if current is None or current.status != "running":
            return None
        with self.store.change(actor=actor, note=f"fail job {page_id}") as change:
            return change.jobs.fail(current.job_id, error)

    def demote_running(self, *, actor: str) -> tuple[JobState, ...]:
        """Fail every running job — the restart demotion, one change for all
        of them. Returns the jobs it closed, so the caller exports the
        affected batches."""
        running = self.store.jobs.running()
        if not running:
            return ()
        with self.store.change(actor=actor, note="demote running jobs") as change:
            return tuple(change.jobs.fail(job.job_id, "server restart") for job in running)
