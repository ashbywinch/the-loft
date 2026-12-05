"""The reconciler's plan: the missing stages, computed from the artefacts.

Unbound, the markers are the truth and the plan is a pure filesystem question;
bound, the live rows are. These tests build a batch's stage state by hand — the
work files, or the rows the stage surface reports — and assert exactly which
stages the reconciler would run, and why. No model, no images.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, override

import pytest
from PIL import Image

from loft.live.errors import LeaseLost
from loft.live.job_row import JobState
from loft.live.protocols import JobSurface, StageSurface
from pipeline.batch_record import BatchRecord
from pipeline.boundary import Boundary
from pipeline.reconcile import Reconciler, plan_for
from pipeline.rows_reading import Correction, RowsReading
from tools.loft_paths import LoftPaths


def _record(work: Path, pages: tuple[str, ...] = ("p1.jpg",), batch_id: str = "adopt-20260101-000000") -> BatchRecord:
    folder = work.parent / "scans" / batch_id
    folder.mkdir(parents=True, exist_ok=True)
    for page in pages:
        _ = (folder / page).write_bytes(b"\xff\xd8 page")
    return BatchRecord(
        batch_id=batch_id,
        path=folder,
        status="review",
        arrived_at="2026-01-01T00:00:00+00:00",
        pages={page: f"hash-{page}" for page in pages},
        fingerprint=[f"hash-{page}" for page in pages],
    )


def _artefact(work: Path, batch_id: str, rel: str, content: str = "") -> None:
    path = work / batch_id / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(content, encoding="utf-8")


class _Rows(StageSurface):
    """The bound surface as the planner sees it: the live rows' answers."""

    def __init__(
        self,
        categories: dict[str, str],
        *,
        rotations: dict[str, int] | None = None,
        readings: dict[str, RowsReading] | None = None,
        corrections: dict[str, Correction] | None = None,
        documents: bool = False,
    ) -> None:
        self._categories: dict[str, str] = dict(categories)
        self._rotations: dict[str, int] = dict(rotations) if rotations is not None else dict.fromkeys(categories, 0)
        self._readings: dict[str, RowsReading] = dict(readings or {})
        self._corrections: dict[str, Correction] = dict(corrections or {})
        self._documents: bool = documents

    @override
    def categories(self, batch_id: str) -> dict[str, str]:
        return dict(self._categories)

    @override
    def rotations(self, batch_id: str) -> dict[str, int]:
        return dict(self._rotations)

    @override
    def reading(self, batch_id: str, page: str) -> RowsReading | None:
        return self._readings.get(page)

    @override
    def correction(self, batch_id: str, page: str) -> Correction | None:
        return self._corrections.get(page)

    @override
    def page_text(self, batch_id: str, page: str) -> str | None:
        reading = self._readings.get(page)
        if reading is None:
            return None
        return "\n".join(str(line.get("text", "")) for line in reading.lines)

    @override
    def grouped(self, batch_id: str) -> bool:
        return self._documents

    @override
    def has_direct_read(self, batch_id: str, page: str) -> bool:
        reading = self._readings.get(page)
        return reading is not None and any(line.get("box_source") == "direct" for line in reading.lines)

    @override
    def restart(self, batch_id: str) -> None:
        raise AssertionError("planning never writes")

    @override
    def classify(self, batch_id: str, categories: Mapping[str, str]) -> dict[str, Any]:
        raise AssertionError("planning never writes")

    @override
    def orient(self, batch_id: str, rotations: Mapping[str, int]) -> None:
        raise AssertionError("planning never writes")

    @override
    def read(self, batch_id: str, page: str, reading: RowsReading) -> None:
        raise AssertionError("planning never writes")

    @override
    def group(self, batch_id: str, boundaries: Sequence[Boundary]) -> None:
        raise AssertionError("planning never writes")

    @override
    def direct(self, batch_id: str, page: str, reading: RowsReading, *, kind: str) -> None:
        raise AssertionError("planning never writes")


class _RestartingRows(_Rows):
    """A surface whose restart is recorded, and whose reads record whether the
    restart had already happened. It keeps reporting the current rows (the real
    restart's clearing is pinned in tests/live/test_stage_writes.py); this double
    pins that the reconciler restarts before it plans."""

    def __init__(self) -> None:
        super().__init__({"p1.jpg": "photograph"}, documents=True)
        self.restarts: list[str] = []
        self.reads_after_restart: list[str] = []

    @override
    def restart(self, batch_id: str) -> None:
        self.restarts.append(batch_id)

    @override
    def categories(self, batch_id: str) -> dict[str, str]:
        if self.restarts:
            self.reads_after_restart.append("categories")
        return super().categories(batch_id)


class _Jobs(JobSurface):
    """The pass lease as the reconciler sees it: claimed, renewed, closed."""

    def __init__(self, claim: bool = True, renewable: bool = True, finish_lost: bool = False) -> None:
        self.claimable: bool = claim
        self.renewable: bool = renewable
        self.finish_lost: bool = finish_lost
        self.begun: list[str] = []
        self.finished: list[str] = []
        self.failed: list[tuple[str, str]] = []
        self.renewed: int = 0

    @override
    def begin(
        self, batch_id: str, *, owner: str, ttl_seconds: int = JobState.DEFAULT_LEASE_SECONDS, now: str | None = None
    ) -> JobState | None:
        self.begun.append(batch_id)
        if not self.claimable:
            return None
        return JobState(
            job_id="job-1",
            kind="reconcile",
            entity_kind="batch",
            entity_id=batch_id,
            status="running",
        )

    @override
    def renew(
        self, job_id: str, *, owner: str, ttl_seconds: int = JobState.DEFAULT_LEASE_SECONDS, now: str | None = None
    ) -> JobState:
        self.renewed += 1
        if not self.renewable:
            raise LeaseLost(job_id, owner)
        return JobState(job_id=job_id, kind="reconcile", entity_kind="batch", entity_id="batch", status="running")

    @override
    def finish(self, job_id: str, *, owner: str) -> JobState:
        if self.finish_lost:
            raise LeaseLost(job_id, owner)
        self.finished.append(job_id)
        return JobState(job_id=job_id, kind="reconcile", entity_kind="batch", entity_id="batch", status="done")

    @override
    def fail(self, job_id: str, *, owner: str, error: str) -> JobState:
        self.failed.append((job_id, error))
        return JobState(job_id=job_id, kind="reconcile", entity_kind="batch", entity_id="batch", status="failed")

    @override
    def expire(self, *, now: str | None = None) -> tuple[str, ...]:
        return ()

    @override
    def alive(self, batch_id: str, *, now: str | None = None) -> bool:
        return self.claimable


def _live_reading(page: str, *, corrected: str = "") -> RowsReading:
    """A page's reading as the live rows already hold it."""
    return RowsReading(
        page=page,
        width=10,
        height=10,
        corrected=corrected,
        lines=[
            {
                "index": 0,
                "text": "dear mum",
                "box": [0, 0, 10, 5],
                "orientation": 0,
                "box_source": "reader",
                "words": [],
            }
        ],
    )


def test_a_complete_batch_needs_nothing(tmp_path: Path) -> None:
    work = tmp_path / "work"
    record = _record(work)
    batch = record.batch_id
    _artefact(
        work,
        batch,
        "classify.json",
        json.dumps({"p1.jpg": {"kind": "handwriting", "confidences": {"handwriting": 0.9}}}),
    )
    _artefact(work, batch, "oriented/p1.jpg", "upright")
    _artefact(work, batch, "ocr-guess/p1.txt", "text")
    _artefact(work, batch, "ocr-guess/p1.rows.json", "{}")
    _artefact(work, batch, "ocr-guess/boundaries.json", "[]")
    plan = plan_for(record, work)
    assert plan.stages == ()
    assert plan.reasons == ()


def test_a_missing_classification_is_the_first_gap(tmp_path: Path) -> None:
    work = tmp_path / "work"
    record = _record(work, pages=("p1.jpg", "p2.jpg"))
    plan = plan_for(record, work)
    assert plan.stages[0] == "classify"
    assert "2 page(s) have no category" in plan.reasons[0]


def _read_page(work: Path, batch: str, corrected: str = "") -> None:
    """A read row page: classification, orientation, the text, the reading and
    its grouping — the state a correction arrives on top of."""
    _artefact(
        work,
        batch,
        "classify.json",
        json.dumps({"p1.jpg": {"kind": "handwriting", "confidences": {"handwriting": 0.9}}}),
    )
    _artefact(work, batch, "oriented/p1.jpg", "upright")
    _artefact(work, batch, "ocr-guess/p1.txt", "text")
    _artefact(
        work,
        batch,
        "ocr-guess/p1.rows.json",
        json.dumps({"page": "p1.jpg", "width": 10, "height": 10, "revision": 1, "corrected": corrected, "lines": []}),
    )
    _artefact(work, batch, "ocr-guess/boundaries.json", "[]")


def _drawn(work: Path, batch: str, lines: list) -> None:
    _artefact(work, batch, "ocr-guess/p1.row-adjustments.json", json.dumps({"lines": lines}))


def test_a_corrected_page_awaits_a_re_read(tmp_path: Path) -> None:
    """The drawn lines outdate the reading, and the read marker is the draft
    read's own receipt — so the plan must compare the reading's correction sha
    with the file's, or a correction is never read back."""
    work = tmp_path / "work"
    record = _record(work)
    _read_page(work, record.batch_id)
    _drawn(work, record.batch_id, [[[0.1, 0.1], [0.9, 0.1]]])
    plan = plan_for(record, work)
    assert plan.stages == ("read",)
    assert "re-read" in plan.reasons[0]


def test_a_reading_that_carries_the_drawn_lines_is_current(tmp_path: Path) -> None:
    work = tmp_path / "work"
    record = _record(work)
    _read_page(work, record.batch_id)
    _drawn(work, record.batch_id, [[[0.1, 0.1], [0.9, 0.1]]])
    drawn = work / record.batch_id / "ocr-guess" / "p1.row-adjustments.json"
    drawn_sha = hashlib.sha256(drawn.read_bytes()).hexdigest()
    _read_page(work, record.batch_id, corrected=drawn_sha)
    assert plan_for(record, work).stages == ()


def test_an_empty_correction_is_not_a_re_read(tmp_path: Path) -> None:
    """ "Rows are right" records the check with nothing to read again."""
    work = tmp_path / "work"
    record = _record(work)
    _read_page(work, record.batch_id)
    _drawn(work, record.batch_id, [])
    assert plan_for(record, work).stages == ()


def test_a_printed_page_needs_no_row_read(tmp_path: Path) -> None:
    work = tmp_path / "work"
    record = _record(work)
    batch = record.batch_id
    _artefact(
        work, batch, "classify.json", json.dumps({"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}})
    )
    _artefact(work, batch, "oriented/p1.jpg", "upright")
    _artefact(work, batch, "ocr-guess/p1.txt", "text")
    _artefact(work, batch, "ocr-guess/p1.printed.json", "{}")
    plan = plan_for(record, work)
    assert plan.stages == ("group",)  # read is done; only the pile's grouping remains


def test_an_old_vocabulary_record_is_reclassified(tmp_path: Path) -> None:
    """A `text` classification cannot say whether the page is printed or
    handwritten, so it cannot route the read (direct or rows): the reconciler
    classifies the page again rather than guessing."""
    work = tmp_path / "work"
    record = _record(work)
    batch = record.batch_id
    _artefact(work, batch, "classify.json", json.dumps({"p1.jpg": {"kind": "text", "confidences": {"text": 0.9}}}))
    _artefact(work, batch, "oriented/p1.jpg", "upright")
    _artefact(work, batch, "ocr-guess/p1.txt", "text")
    plan = plan_for(record, work)
    assert plan.stages[0] == "classify"
    assert "old category" in plan.reasons[0]


def test_a_direct_read_needs_no_orientation(tmp_path: Path) -> None:
    """A printed page is read from the raw page: orientation is the row
    pipeline's need, not the read's."""
    work = tmp_path / "work"
    record = _record(work)
    batch = record.batch_id
    _artefact(
        work, batch, "classify.json", json.dumps({"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}})
    )
    plan = plan_for(record, work)
    assert "orient" not in plan.stages


def test_missing_grouping_alone_is_one_stage(tmp_path: Path) -> None:
    """A pile that is read but not grouped needs the one stage: grouping."""
    work = tmp_path / "work"
    record = _record(work)
    batch = record.batch_id
    _artefact(
        work, batch, "classify.json", json.dumps({"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}})
    )
    _artefact(work, batch, "ocr-guess/p1.printed.json", "{}")
    _artefact(work, batch, "ocr-guess/p1.txt", "TEXT")
    plan = plan_for(record, work)
    assert plan.stages == ("group",)


def test_a_failing_stage_is_journalled_and_raised(tmp_path: Path) -> None:
    """A stage that cannot run is journalled with its error, and the failure
    reaches the caller — nothing is swallowed and nothing is retried."""
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    record = _record(paths.work_dir)
    batch = record.batch_id
    classify = json.dumps({"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}})
    _artefact(paths.work_dir, batch, "classify.json", classify)
    _artefact(paths.work_dir, batch, "ocr-guess/p1.printed.json", "{}")
    _artefact(paths.work_dir, batch, "ocr-guess/p1.txt", "TEXT")

    def refuse(_system: str, _user: str) -> str:
        raise RuntimeError("the boundary call refused")

    reconciler = Reconciler(paths, write_line=lambda line: None, client=refuse)
    with pytest.raises(RuntimeError, match="refused"):  # the stage's own failure, journalled
        reconciler.run(record)
    events = [json.loads(line) for line in (paths.work_dir / batch / "events.jsonl").read_text().splitlines()]
    assert events[0]["stage"] == "group" and events[0]["action"] == "run"
    assert events[-1]["action"] == "failed" and "Error" in events[-1]["error"]


def test_a_batch_with_nothing_missing_is_left_alone(tmp_path: Path) -> None:
    """A complete batch logs one line and journals nothing: no work, no write."""
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    record = _record(paths.work_dir)
    batch = record.batch_id
    photograph = json.dumps({"p1.jpg": {"kind": "photograph", "confidences": {"photograph": 0.9}}})
    _artefact(paths.work_dir, batch, "classify.json", photograph)
    _artefact(paths.work_dir, batch, "ocr-guess/boundaries.json", "[]")
    lines: list[str] = []
    reconciler = Reconciler(paths, write_line=lines.append)
    plan = reconciler.run(record)
    assert plan.stages == ()
    assert lines == [f"reconcile: {batch} — nothing to do"]
    assert not (paths.work_dir / batch / "events.jsonl").exists()


def test_a_current_batch_plans_nothing_from_the_rows_without_work_files(tmp_path: Path) -> None:
    """Bound, the plan is the rows' answer: no classify.json, rows.json or page
    text anywhere — only the oriented derivative, which stays a file by design."""
    work = tmp_path / "work"
    record = _record(work)
    _artefact(work, record.batch_id, "oriented/p1.jpg", "upright")
    rows = _Rows(
        {"p1.jpg": "handwriting"},
        readings={"p1.jpg": _live_reading("p1.jpg")},
        documents=True,
    )

    plan = plan_for(record, work, rows)

    assert plan.stages == ()
    assert plan.reasons == ()
    assert not (work / record.batch_id / "classify.json").exists()
    assert not (work / record.batch_id / "ocr-guess").exists()


def test_a_gap_in_the_rows_plans_only_that_stage(tmp_path: Path) -> None:
    """One missing row plans its one stage: an absent reading the read, an
    absent grouping the group."""
    work = tmp_path / "work"
    record = _record(work)
    _artefact(work, record.batch_id, "oriented/p1.jpg", "upright")

    unread = _Rows({"p1.jpg": "handwriting"}, documents=True)
    assert plan_for(record, work, unread).stages == ("read",)

    ungrouped = _Rows({"p1.jpg": "handwriting"}, readings={"p1.jpg": _live_reading("p1.jpg")})
    plan = plan_for(record, work, ungrouped)
    assert plan.stages == ("group",)
    assert "not grouped" in plan.reasons[0]


def test_a_live_correction_outdates_the_reading(tmp_path: Path) -> None:
    """The correction's sha comes from the `row_adjustments` row: a reading
    that does not carry it is a page to re-read."""
    work = tmp_path / "work"
    record = _record(work)
    _artefact(work, record.batch_id, "oriented/p1.jpg", "upright")
    drawn = b'{"lines": [[[0.1, 0.1], [0.9, 0.1]]]}'
    rows = _Rows(
        {"p1.jpg": "handwriting"},
        readings={"p1.jpg": _live_reading("p1.jpg")},
        corrections={"p1.jpg": Correction(hashlib.sha256(drawn).hexdigest(), drawn)},
        documents=True,
    )

    plan = plan_for(record, work, rows)

    assert plan.stages == ("read",)
    assert "re-read" in plan.reasons[0]


def test_a_reading_that_carries_the_live_correction_is_current(tmp_path: Path) -> None:
    work = tmp_path / "work"
    record = _record(work)
    _artefact(work, record.batch_id, "oriented/p1.jpg", "upright")
    drawn = b'{"lines": [[[0.1, 0.1], [0.9, 0.1]]]}'
    sha = hashlib.sha256(drawn).hexdigest()
    rows = _Rows(
        {"p1.jpg": "handwriting"},
        readings={"p1.jpg": _live_reading("p1.jpg", corrected=sha)},
        corrections={"p1.jpg": Correction(sha, drawn)},
        documents=True,
    )

    assert plan_for(record, work, rows).stages == ()


def test_an_empty_live_correction_is_not_a_re_read(tmp_path: Path) -> None:
    """ "Rows are right" records the check with nothing to read again."""
    work = tmp_path / "work"
    record = _record(work)
    _artefact(work, record.batch_id, "oriented/p1.jpg", "upright")
    drawn = b'{"lines": []}'
    rows = _Rows(
        {"p1.jpg": "handwriting"},
        readings={"p1.jpg": _live_reading("p1.jpg")},
        corrections={"p1.jpg": Correction(hashlib.sha256(drawn).hexdigest(), drawn)},
        documents=True,
    )

    assert plan_for(record, work, rows).stages == ()


def test_a_content_changed_pile_plans_every_stage(tmp_path: Path) -> None:
    """A pile whose bytes changed has no current stage: the read-only plan
    says so, because the run restarts before it plans."""
    work = tmp_path / "work"
    record = _record(work)
    record.content_changed = True

    plan = plan_for(record, work)

    assert plan.stages == ("classify", "orient", "read", "group")
    assert "content changed" in plan.reasons[0]


def test_the_reconciler_restarts_a_content_changed_pile_before_it_plans(tmp_path: Path) -> None:
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    record = _record(paths.work_dir)
    record.content_changed = True
    rows = _RestartingRows()
    lines: list[str] = []

    plan = Reconciler(paths, write_line=lines.append, stages=rows).run(record)

    assert rows.restarts == [record.batch_id]
    assert rows.reads_after_restart == ["categories"]  # the plan read the rows after the restart
    assert plan.stages == ()
    assert lines == [f"reconcile: {record.batch_id} — nothing to do"]


def test_the_reconciler_resumes_from_the_rows(tmp_path: Path) -> None:
    """A restarted pass plans from the rows: a current batch does nothing, and
    the surface reaches the plan through the reconciler."""
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    record = _record(paths.work_dir)
    _artefact(paths.work_dir, record.batch_id, "oriented/p1.jpg", "upright")
    rows = _Rows(
        {"p1.jpg": "handwriting"},
        readings={"p1.jpg": _live_reading("p1.jpg")},
        documents=True,
    )
    lines: list[str] = []

    plan = Reconciler(paths, write_line=lines.append, stages=rows).run(record)

    assert plan.stages == ()
    assert lines == [f"reconcile: {record.batch_id} — nothing to do"]


def test_a_live_lease_holds_the_pass(tmp_path: Path) -> None:
    """A live pass's lease decides: the second worker claims nothing and runs
    no stage."""
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    record = _record(paths.work_dir)
    jobs = _Jobs(claim=False)
    lines: list[str] = []

    plan = Reconciler(paths, write_line=lines.append, stages=_Rows({}), jobs=jobs).run(record)

    assert plan.stages == ()
    assert jobs.begun == [record.batch_id]
    assert "live pass holds it" in lines[0]


def test_a_current_batch_claims_no_job(tmp_path: Path) -> None:
    """A no-op sweep writes nothing — not even a job row."""
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    record = _record(paths.work_dir)
    jobs = _Jobs()

    plan = Reconciler(
        paths,
        write_line=lambda _line: None,
        stages=_Rows({"p1.jpg": "photograph"}, documents=True),
        jobs=jobs,
    ).run(record)

    assert plan.stages == ()
    assert jobs.begun == []
    assert jobs.finished == []


def test_a_failed_pass_closes_its_job_as_failed(tmp_path: Path) -> None:
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    record = _record(paths.work_dir)
    batch = record.batch_id
    _artefact(paths.work_dir, batch, "classify.json", json.dumps({"p1.jpg": {"kind": "printed"}}))
    _artefact(paths.work_dir, batch, "ocr-guess/p1.printed.json", "{}")
    _artefact(paths.work_dir, batch, "ocr-guess/p1.txt", "TEXT")

    def refuse(_system: str, _user: str) -> str:
        raise RuntimeError("the boundary call refused")

    jobs = _Jobs()
    reconciler = Reconciler(paths, write_line=lambda _line: None, client=refuse, jobs=jobs)
    with pytest.raises(RuntimeError, match="refused"):
        reconciler.run(record)

    assert jobs.failed and jobs.failed[0][0] == "job-1"
    assert "refused" in jobs.failed[0][1]
    assert jobs.finished == []
    assert jobs.renewed == 1  # the stage's announce kept the lease fresh


def test_a_lost_lease_aborts_the_pass(tmp_path: Path) -> None:
    """A pass that cannot renew its lease has been taken over; it must stop
    rather than write over the new owner's work."""
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    record = _record(paths.work_dir)
    batch = record.batch_id
    _artefact(paths.work_dir, batch, "classify.json", json.dumps({"p1.jpg": {"kind": "printed"}}))
    _artefact(paths.work_dir, batch, "ocr-guess/p1.printed.json", "{}")
    _artefact(paths.work_dir, batch, "ocr-guess/p1.txt", "TEXT")

    def client(_system: str, _user: str) -> str:
        raise AssertionError("the pass lost its lease before the model call")

    jobs = _Jobs(renewable=False)
    reconciler = Reconciler(paths, write_line=lambda _line: None, client=client, jobs=jobs)
    with pytest.raises(LeaseLost, match="leased by another pass"):
        reconciler.run(record)

    assert jobs.failed and jobs.failed[0][0] == "job-1"
    assert "leased by another pass" in jobs.failed[0][1]  # the recorded error is the takeover itself


def test_a_finish_after_a_takeover_surfaces(tmp_path: Path) -> None:
    """The work is in the rows, but a pass that cannot close its job says so
    rather than hiding the takeover; the caller's next plan re-plans from the
    rows and pays for nothing twice."""
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    record = _record(paths.work_dir)
    batch = record.batch_id
    Image.new("RGB", (10, 12), "white").save(record.path / "p1.jpg")  # the grouping measures a real page
    _artefact(paths.work_dir, batch, "classify.json", json.dumps({"p1.jpg": {"kind": "printed"}}))
    _artefact(paths.work_dir, batch, "ocr-guess/p1.printed.json", "{}")
    _artefact(paths.work_dir, batch, "ocr-guess/p1.txt", "TEXT")

    calls: list[str] = []

    def chat(_system: str, _user: str) -> str:
        calls.append("the stage ran")
        return json.dumps(
            {"pages": [{"page": "p1.jpg", "text": "TEXT", "starts_document": True, "ends_document": True}]}
        )

    jobs = _Jobs(finish_lost=True)
    reconciler = Reconciler(paths, write_line=lambda _line: None, client=chat, jobs=jobs)

    with pytest.raises(LeaseLost):
        reconciler.run(record)

    assert calls == ["the stage ran"]  # the work landed; the close is what surfaced


def test_the_reconciler_runs_only_the_gap(tmp_path: Path) -> None:
    """The reconciler completes exactly the missing stage: a batch that is
    classified and read but not grouped makes one boundary call and no page
    read; a batch with nothing missing calls neither seam."""
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    record = _record(paths.work_dir)
    batch = record.batch_id
    Image.new("RGB", (10, 12), "white").save(record.path / "p1.jpg")  # the grouping measures a real page
    _artefact(
        paths.work_dir,
        batch,
        "classify.json",
        json.dumps({"p1.jpg": {"kind": "printed", "confidences": {"printed": 0.9}}}),
    )
    _artefact(paths.work_dir, batch, "ocr-guess/p1.printed.json", "{}")
    _artefact(paths.work_dir, batch, "ocr-guess/p1.txt", "READ ALREADY")
    reads: list[Path] = []
    boundaries: list[tuple[str, str]] = []

    def vision(image: Path) -> Any:
        reads.append(image)
        raise AssertionError("the page is already read: the reconciler must not pay for it again")

    def chat(system: str, user: str) -> str:
        boundaries.append((system, user))
        return json.dumps(
            {"pages": [{"page": "p1.jpg", "text": "READ ALREADY", "starts_document": True, "ends_document": True}]}
        )

    reconciler = Reconciler(paths, write_line=lambda line: None, client=chat, printed=vision)
    plan = reconciler.run(record)
    assert plan.stages == ("group",)
    assert reads == []  # the read is current: the vision seam was never called
    assert len(boundaries) == 1
    assert (paths.work_dir / batch / "ocr-guess" / "boundaries.json").is_file()
