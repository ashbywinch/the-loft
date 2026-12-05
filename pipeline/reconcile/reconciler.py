"""Reconciler."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from loft.live.errors import LeaseLost
from pipeline.batch_record import BatchRecord
from pipeline.chain import BatchRun
from pipeline.reconcile.journal_event import JournalEvent
from pipeline.reconcile.plan import Plan
from pipeline.reconcile.plan_for import plan_for
from pipeline.registry import list_batches, load_batch
from pipeline.stage_table import StageInputs, run_plan
from tools.loft_paths import LoftPaths

if TYPE_CHECKING:
    from loft.live.protocols import JobSurface, StageSurface


class Reconciler:
    """Plan one batch from its artefacts, then run the gap.

    ``write_line`` is the operator's log (one line per decision); the same
    events are appended to the batch's journal (``work/<batch>/events.jsonl``),
    the durable record of what ran and why."""

    # the seams are all optional-with-defaults (a log sink, the client, the
    # vision read, the live surfaces) — one options object would only move them
    # lucidlint: ignore long-param-list the constructor is the test seams' home
    def __init__(
        self,
        paths: LoftPaths,
        *,
        write_line: Callable[[str], None] = print,
        client: Callable[[str, str], str] | None = None,
        printed: Callable[[Path], Any] | None = None,
        stages: StageSurface | None = None,
        jobs: JobSurface | None = None,
    ) -> None:
        self.paths: LoftPaths = paths
        self.write_line: Callable[[str], None] = write_line
        self.client: Callable[[str, str], str] | None = client
        self.printed: Callable[[Path], Any] | None = printed  # the vision read's seam (page → (text, answer))
        self.stages: StageSurface | None = stages  # the classify/orient write surface (B6a-ii)
        self.jobs: JobSurface | None = jobs  # the pass lease (C2); unbound, no lease
        self._pass: tuple[str, str] | None = None  # (job id, owner) while a claimed pass runs

    # ---- planning -------------------------------------------------------
    def plan(self) -> list[Plan]:
        """Every batch's gap, the registry being the list of batches."""
        return [plan_for(record, self.paths.work_dir, self.stages) for record in list_batches(self.paths.registry_dir)]

    def plan_batch(self, record: BatchRecord) -> Plan:
        """The stages this batch still needs, with the reason for each. Never
        writes and never calls a model."""
        return plan_for(record, self.paths.work_dir, self.stages)

    # ---- running --------------------------------------------------------
    def run(self, record: BatchRecord) -> Plan:
        """Run the batch's missing stages under one claimed pass lease.

        Nothing is retried here: a failure closes the job as failed (visible,
        with its attempts) and is raised to the caller, which decides when the
        batch is looked at again (an event or a resync). A pass that dies stops
        renewing, so its lease expires and the resync returns the job to
        pending — the next pass takes it over as a new attempt."""
        run = BatchRun(
            record.batch_id,
            work_dir=self.paths.work_dir,
            registry_dir=self.paths.registry_dir,
            archive_dir=self.paths.archive_dir,
            stages=self.stages,
        )
        # a current batch writes nothing, not even a job: the resync runs every
        # batch every few minutes, and a job row per no-op pass would grow the
        # table forever. A changed pile's plan is all stages, so it still claims.
        initial = self.plan_batch(record)
        if not initial.stages:
            self.write_line(f"reconcile: {record.batch_id} — nothing to do")
            return initial
        owner = f"pass-{os.getpid()}-{uuid4().hex[:8]}"
        job = None
        if self.jobs is not None:
            job = self.jobs.begin(record.batch_id, owner=owner)
            if job is None:
                self.write_line(f"reconcile: {record.batch_id} — a live pass holds it, or it has failed too often")
                return Plan(record.batch_id, (), ())
        self._pass = (job.job_id, owner) if job is not None else None
        try:
            plan = self._run(record, run)
        except Exception as exc:
            if job is not None:
                assert self.jobs is not None  # a job exists only when the surface is bound
                try:
                    _ = self.jobs.fail(job.job_id, owner=owner, error=f"{type(exc).__name__}: {exc}")
                except Exception as close_exc:  # the pass's own failure is the one to raise
                    self.write_line(f"reconcile: {record.batch_id} — the job's failure was not recorded: {close_exc}")
                    raise exc from close_exc
            raise
        finally:
            self._pass = None
        if job is not None:
            assert self.jobs is not None
            try:
                _ = self.jobs.finish(job.job_id, owner=owner)
            except LeaseLost:  # lucidlint: ignore swallow the rows are the completion; a newer pass re-plans from them
                # the work landed, but a newer pass owns the job now: the rows
                # are the completion, so the next plan sees the stages current
                self.write_line(
                    f"reconcile: {record.batch_id} — finished after losing its lease; "
                    "the job now belongs to a newer pass"
                )
        return plan

    def _run(self, record: BatchRecord, run: BatchRun) -> Plan:
        """The claimed pass: restart a changed pile, plan, run, journal."""
        # a changed pile restarts every stage: the restart is a write, so it
        # happens here, before the plan (the read-only --plan already shows every
        # stage for the flag)
        _ = run.restart_if_changed(record)
        plan = self.plan_batch(record)
        if not plan.stages:
            self.write_line(f"reconcile: {record.batch_id} — nothing to do")
            return plan
        self.write_line(f"reconcile: {record.batch_id} — running {', '.join(plan.stages)}")
        run.update_status(record, BatchRecord.STATUS_PROCESSING)  # stamps the pass (pid, host, time)
        started = datetime.now(UTC)
        log = _RunJournal(self, record.batch_id)
        try:
            _ = run_plan(
                run,
                record,
                inputs=StageInputs(client=self.client, printed=self.printed),
                on_stage=log.announce,
                on_done=log.finished,
            )
        except Exception as exc:
            self._journal(
                record.batch_id,
                JournalEvent(
                    stage=plan.stages[len(log.done)] if len(log.done) < len(plan.stages) else "reconcile",
                    action="failed",
                    error=f"{type(exc).__name__}: {exc}",
                ),
            )
            raise
        run.update_status(load_batch(record.batch_id, self.paths.registry_dir), BatchRecord.STATUS_REVIEW)
        took_ms = int((datetime.now(UTC) - started).total_seconds() * 1000)
        self.write_line(f"reconcile: {record.batch_id} — {', '.join(log.done)} done in {took_ms} ms")
        self._journal(record.batch_id, JournalEvent(action="reconciled", stages=log.done, duration_ms=took_ms))
        return Plan(record.batch_id, tuple(log.done), plan.reasons[: len(log.done)])

    def _renew_pass(self) -> None:
        """Keep the claimed pass's lease fresh while its stages run.

        A lease that cannot be renewed has been taken over: continuing would
        write a second pass's work over the new owner's, so the pass aborts."""
        if self.jobs is None or self._pass is None:
            return
        job_id, owner = self._pass
        _ = self.jobs.renew(job_id, owner=owner)  # LeaseLost aborts the pass

    def _journal(self, batch_id: str, event: JournalEvent) -> None:
        """Append one event to the batch's journal — the durable log of what
        ran, when, and why (the markers stay the truth; the journal is the
        record of decisions)."""
        path = self.paths.work_dir / batch_id / "events.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"ts": datetime.now(UTC).isoformat(timespec="seconds"), **event.to_dict()}
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


class _RunJournal:
    """One batch run's log lines and journal entries — the callbacks the stage
    loop calls, not closures over the run's locals."""

    def __init__(self, reconciler: Reconciler, batch_id: str) -> None:
        self.reconciler: Reconciler = reconciler
        self.batch_id: str = batch_id
        self.done: list[str] = []

    def announce(self, name: str, reason: str) -> None:
        self.reconciler._renew_pass()
        self.reconciler.write_line(f"  {reason}")
        self.reconciler._journal(self.batch_id, JournalEvent(stage=name, action="run", reason=reason))

    def finished(self, name: str, duration_ms: int) -> None:
        self.done.append(name)
        self.reconciler._journal(self.batch_id, JournalEvent(stage=name, action="done", duration_ms=duration_ms))
