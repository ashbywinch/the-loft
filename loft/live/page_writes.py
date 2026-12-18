"""The page work write surface — the reviewer's row correction (B4a) and the
pipeline's classification and orientation (B6a-ii).

TECHSPEC/08 §19.4 and REWRITE-PLAN B4a: the drawn row lines are one `Change`.
The correction is a blob (`row_adjustments`), and the page's rows derive from
the reading plus that blob — the write records what the reviewer drew and
never rebuilds the rows, so a re-read's newer rows are not silently replaced
by an older correction (TECHSPEC/05 §18.4). The page's revision advances, the
optimistic token the review's other writes check against.

B6a-ii: the classifier's category and the orient pass's rotation are one
`Change` each — a batch of pages, one event per page, and a page already at
the answer keeps its row so a re-run writes nothing.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime

from loft.document.stages import PageStatus
from loft.live.job_row import JobClaim, JobState
from loft.live.page_row import PageState, RowCheck, RowLink, RowTick
from loft.live.protocols import BatchStore
from loft.records.rows_reading import RowsReading


class PageWrites:
    """The page's write surface: the review's row correction and rotation, and
    the pipeline's classify and orient — one change each."""

    def __init__(self, store: BatchStore) -> None:
        self.store: BatchStore = store

    def correct_rows(self, page_id: str, adjustments: bytes, *, actor: str) -> PageState:
        """Record the reviewer's drawn lines as the page's current correction."""
        with self.store.change(actor=actor, note=f"correct rows {page_id}") as change:
            return change.pages.correct(page_id, adjustments, adjustment_at=datetime.now(UTC).isoformat())

    def set_checks(
        self,
        page_id: str,
        ticks: tuple[RowTick, ...],
        *,
        reviewer_person_id: str,
        actor: str,
    ) -> PageState:
        """Record one reviewer's ticks on the page — one change; every other
        reviewer's ticks on the page stay."""
        at = datetime.now(UTC).isoformat()
        mine = tuple(
            RowCheck(
                page_id=page_id,
                ordinal=tick.ordinal,
                reviewer_person_id=reviewer_person_id,
                state=tick.state,
                at=at,
            )
            for tick in ticks
        )
        with self.store.change(actor=actor, note=f"check rows {page_id}") as change:
            others = tuple(
                check for check in change.pages.checks(page_id) if check.reviewer_person_id != reviewer_person_id
            )
            return change.pages.set_checks(page_id, others + mine)

    def set_links(self, page_id: str, links: tuple[RowLink, ...], *, actor: str) -> PageState:
        """Record the page's insertion links — one change; the reading, rows
        and ticks are untouched."""
        with self.store.change(actor=actor, note=f"place points {page_id}") as change:
            return change.pages.set_links(page_id, links)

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

    def classify(self, categories: Mapping[str, str], *, actor: str) -> tuple[PageState, ...]:
        """Record the classifier's category for each page — one change.

        A page whose category is already the answer keeps its row, so a re-run
        of the stage writes nothing. The page's status stays the import's until
        the read stage owns it (B6b)."""
        changed: dict[str, str] = {}
        for page_id, category in categories.items():
            if self.store.pages.require(page_id).category != category:
                changed[page_id] = category
        if not changed:
            return ()
        with self.store.change(actor=actor, note="classify") as change:
            saved: list[PageState] = []
            for page_id, category in sorted(changed.items()):
                current = change.pages.require(page_id)
                updated = replace(current, category=category)
                if PageStatus.of(current.status) is PageStatus.NEW:
                    updated = replace(updated, status=PageStatus.CLASSIFIED.value)
                saved.append(change.pages.save(updated, base=current.revision))
            return tuple(saved)

    def orient(self, rotations: Mapping[str, int], *, actor: str) -> tuple[PageState, ...]:
        """Record the page's upright orientation — one change.

        A page already at its rotation keeps its row, so a re-run writes
        nothing. The turned image is the stage's own derivative and is written
        by the caller after this change, so a crash leaves the row (the retry
        is a no-op) rather than an image with no rotation."""
        changed: dict[str, int] = {}
        for page_id, rotation in rotations.items():
            if self.store.pages.require(page_id).rotation != rotation:
                changed[page_id] = rotation
        if not changed:
            return ()
        with self.store.change(actor=actor, note="orient") as change:
            saved: list[PageState] = []
            for page_id, rotation in sorted(changed.items()):
                current = change.pages.require(page_id)
                updated = replace(current, rotation=rotation)
                if PageStatus.of(current.status) in (PageStatus.NEW, PageStatus.CLASSIFIED):
                    updated = replace(updated, status=PageStatus.ORIENTED.value)
                saved.append(change.pages.save(updated, base=current.revision))
            return tuple(saved)

    def read(self, page_id: str, reading: RowsReading, *, actor: str) -> PageState:
        """Record the page's reading — one change: its blob, its rows and the
        page's revision. The store sets the blob's rotation and revision from
        the page; the corrected sha travels with the blob."""
        status = PageStatus.TRANSCRIPTS_PROPOSED if reading.is_direct() else PageStatus.ROWS_PENDING
        with self.store.change(actor=actor, note=f"read {page_id}") as change:
            current = change.pages.require(page_id)
            return change.pages.save(
                replace(current, status=status.value),
                reading=reading,
                base=current.revision,
            )

    def start_job(self, page_id: str, kind: str, *, actor: str) -> JobState:
        """Open one running job for the page — one change, the actor's lease."""
        with self.store.change(actor=actor, note=f"start {kind} {page_id}") as change:
            return change.jobs.start(JobClaim(kind=kind, entity_kind="page", entity_id=page_id, owner=actor))

    def finish_job(self, page_id: str, *, actor: str) -> JobState | None:
        """Close the page's running job as done — one change. No running job
        is a no-op (a duplicate completion writes nothing)."""
        current = self.store.jobs.latest("page", page_id)
        if current is None or current.status != "running":
            return None
        with self.store.change(actor=actor, note=f"finish job {page_id}") as change:
            return change.jobs.finish(current.job_id, owner=actor)

    def fail_job(self, page_id: str, error: str, *, actor: str) -> JobState | None:
        """Close the page's running job as failed — one change."""
        current = self.store.jobs.latest("page", page_id)
        if current is None or current.status != "running":
            return None
        with self.store.change(actor=actor, note=f"fail job {page_id}") as change:
            return change.jobs.fail(current.job_id, error, owner=actor)

    def demote_running(self, *, actor: str) -> tuple[JobState, ...]:
        """Fail every running job — the restart demotion, one change for all
        of them. Returns the jobs it closed, so the caller exports the
        affected batches."""
        running = self.store.jobs.running()
        if not running:
            return ()
        with self.store.change(actor=actor, note="demote running jobs") as change:
            return tuple(change.jobs.fail(job.job_id, "server restart", owner=job.lease_owner) for job in running)
