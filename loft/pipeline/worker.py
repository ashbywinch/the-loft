"""The worker: the machine stages, driven without a person (UR3).

`docs/PRD/pipeline-stages-spec.md` UR3 and `docs/PLAN/pipeline-stages-plan.md`:
scans arrive, the backend notices them itself, and the machine stages run —
classify, orient, read, group — so a page lands in the review queue with no
manual step. Two facts shape this module:

- **the artefacts ARE the queue**: a batch is work while a stage artefact is
  missing, whatever its registry status (a fresh adoption, a `review` batch
  whose grouping never ran, a page whose read was lost). `Reconciler` plans
  that gap and runs only it; the worker supplies the batch list, the
  liveness rule, and the triggers;
- **a page's status is derived** from its stage artefacts
  (`BatchReadings.page_status`), never stored, so no status field can go
  stale. Only the batch's queue state (`pending`/`processing`/`review`) is
  written, through the chain's one status writer, which stamps the pass.

Every step is idempotent: adoption hashes a pile it has already seen and a
stage skips a page whose artefact exists. A sweep is therefore safe to
repeat, and a crash costs at most the batch in flight.

The worker is a separate process from the API server (the plan's seam): the
server never contacts it, and it never serves HTTP.
"""

from __future__ import annotations

import json
import os
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from watchfiles import Change, watch

from loft.live.pipeline_store import VERSION_SUFFIX
from loft.live.registry import RegistryError, list_batches, load_batch, set_status
from loft.pipeline.adopt import is_page_image, register_adopted
from loft.pipeline.batch_failure import BatchFailure
from loft.pipeline.reconcile import Reconciler
from loft.pipeline.sweep_report import SweepReport
from loft.records.adoption_result import AdoptionResult
from loft.records.batch_record import BatchRecord
from loft.records.loft_paths import LoftPaths

if TYPE_CHECKING:
    from loft.live.adopt_writes import AdoptWrites
    from loft.live.protocols import JobSurface, StageSurface

DEFAULT_PATHS = LoftPaths()  # the install's locations; a caller passes its own for a scratch tree


def _is_pile(folder: Path) -> bool:
    """Whether the folder IS a pile: it holds a page image directly.

    A folder with no images of its own is a folder OF piles (the scan area's
    inbox shape: `scans/Loft/inbox/<pile>/`), not a pile — adopting it would
    make one batch of several piles. Descend into it and adopt its children
    instead; a pile that keeps its scans in a subfolder (`pile/2026-08-17/`)
    is reached the same way, because the folder that holds the images is the
    pile."""
    return any(is_page_image(path) for path in folder.iterdir())


def _piles_under(folder: Path) -> list[Path]:
    """The piles a scan-area folder holds: itself when it holds images
    directly, else its child folders that do (recursively)."""
    if _is_pile(folder):
        return [folder]
    return [
        pile for child in sorted(path for path in folder.iterdir() if path.is_dir()) for pile in _piles_under(child)
    ]


def _pid_alive(pid: int) -> bool:
    """Whether a process with this pid exists — the liveness check for a pass
    stamped on this host. PermissionError means it exists and is not ours."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@dataclass(frozen=True)
class BatchConcerns:
    """The batches a set of file changes concerns, and whether the scan area was touched."""

    batches: set[str]
    scan_touched: bool


class Worker:
    """The batch processor: notice the scan area's piles, requeue a dead
    pass's batch, run the queue.

    `paths` is the whole of where it reads and writes; `run_batch` is the one
    seam that starts the chain's machine pass, so a test replaces the pass
    (a model and real images) without faking anything else."""

    # a pass on ANOTHER host is given this long before it is presumed dead;
    # on this host the pass's own pid decides (a killed pass cannot reset its
    # own record, and a real pass can outlive any grace)
    stale_after_seconds = 6 * 60 * 60

    # the seams are all optional-with-defaults (a client, a log sink, a clock,
    # a stale grace, an injected reconciler) — one options object would only
    # move them
    # lucidlint: ignore long-param-list the constructor is the test seams' home
    def __init__(
        self,
        paths: LoftPaths = DEFAULT_PATHS,
        *,
        client: Callable[[str, str], str] | None = None,
        write_line: Callable[[str], None] = print,
        stale_after: float | None = None,
        now: Callable[[], datetime] | None = None,
        reconciler: Reconciler | None = None,
        printed: Callable[[Path], Any] | None = None,
        writes: AdoptWrites | None = None,
        stages: StageSurface | None = None,
        jobs: JobSurface | None = None,
    ) -> None:
        self.paths: LoftPaths = paths
        self.client: Callable[[str, str], str] | None = client
        self.write_line: Callable[[str], None] = write_line
        self._stale_after: float = self.stale_after_seconds if stale_after is None else stale_after
        self._now: Callable[[], datetime] = now or (lambda: datetime.now(UTC))
        self._host: str = socket.gethostname()
        # adoption's live write surface (B6a-i): bound, the registry record's
        # batch, scans and pages follow into the database; unbound, the file
        # path is the rollback
        self.writes: AdoptWrites | None = writes
        # the classify/orient write surface (B6a-ii): bound, the stages write
        # the page rows and the classify exporter writes the work file
        self.stages: StageSurface | None = stages
        # the pass lease (C2): bound, a pass's liveness is its job's lease;
        # unbound, the registry record's pid/host stamp is the rollback
        self.jobs: JobSurface | None = jobs
        # the seam, as a parameter: the reconciler plans and runs one batch;
        # this worker owns the batch list, the live-pass rule and the triggers
        self.reconciler: Reconciler = reconciler or Reconciler(
            paths, write_line=write_line, client=client, printed=printed, stages=stages, jobs=jobs
        )
        self._inflight: set[str] = set()

    def sweep(self) -> SweepReport:
        """One pass: register the scan area's piles, requeue a dead pass's
        batch, then reconcile every batch's missing stages.

        This is the resync: planning is per-page `stat`s, so it is cheap, and
        it is what corrects a missed event, a restart, or a stage whose marker
        was lost. A batch with nothing missing costs nothing."""
        adoptions = self.pickup()
        if self.jobs is not None:
            expired = self.jobs.expire()
            if expired:
                self.write_line(f"worker: {len(expired)} killed pass(es) returned to pending")
        requeued = self.requeue_dead()
        now = self._now()
        processed: list[str] = []
        failed: list[BatchFailure] = []
        for record in list_batches(self.paths.registry_dir):
            if self._pass_alive(record, now):
                continue  # a live pass holds this batch; a second one would race it
            try:
                plan = self.reconciler.run(record)
            # one batch's failure never holds the queue, and is never retried here
            except Exception as exc:
                self.write_line(f"worker: {record.batch_id} FAILED — {type(exc).__name__}: {exc}")
                failed.append(BatchFailure(record.batch_id, f"{type(exc).__name__}: {exc}"))
                continue
            if plan.stages:
                processed.append(record.batch_id)
        return SweepReport(
            adoptions=adoptions,
            processed=tuple(processed),
            failed=tuple(failed),
            requeued=requeued,
        )

    def pickup(self) -> tuple[AdoptionResult, ...]:
        """Register every complete pile in the scan area.

        A pile is a directory holding page images. The scan tools publish a
        finished job atomically (the job directory appears whole), so a
        directory seen here is a pile the scanner finished — the scan area
        never holds a partial one. Adoption is in place and by content
        fingerprint: a pile already registered is a no-op, and one whose
        pages changed comes back as `content-changed`."""
        if not self.paths.scan_area.is_dir():
            return ()
        adopted: list[AdoptionResult] = []
        piles: list[Path] = [
            pile
            for folder in sorted(path for path in self.paths.scan_area.iterdir() if path.is_dir())
            for pile in _piles_under(folder)
        ]
        for folder in piles:
            result = register_adopted(folder, registry_dir=self.paths.registry_dir, work_dir=self.paths.work_dir)
            self._live(result)
            if result.outcome != "already-registered":
                self.write_line(f"pickup: {folder.name} — {result.outcome}")
            adopted.append(result)
        return tuple(adopted)

    def _live(self, result: AdoptionResult) -> None:
        """The database's rows follow the record the adoption wrote (B6a-i).

        The record is read back rather than rebuilt from the pile: adoption
        may have re-associated a moved folder or updated a changed pile, and
        the record is the one that says where the pile and its hashes are now.
        Unbound, the file is the whole record and nothing is written."""
        if self.writes is None:
            return
        record = BatchRecord.from_dict(json.loads(result.path.read_text(encoding="utf-8")))
        _ = self.writes.register(record)

    def requeue_dead(self) -> tuple[str, ...]:
        """Put a batch whose processing pass is gone back in the queue.

        A pass that RAISES resets its own record; one that is killed (the
        terminal closed, a power cut) leaves `processing`, and the queue —
        which is the status — never looks at it again. A record stamped older
        than the grace period is dead; a record with no stamp predates the
        stamping and is dead by definition. `review` is never touched: it may
        be a person's work in progress."""
        requeued: list[str] = []
        now = self._now()
        for record in list_batches(self.paths.registry_dir):
            if record.status != BatchRecord.STATUS_PROCESSING or self._pass_alive(record, now):
                continue
            _ = set_status(record.batch_id, BatchRecord.STATUS_PENDING, self.paths.registry_dir)
            self.write_line(f"requeue: {record.batch_id} — its pass is gone; back in the queue")
            requeued.append(record.batch_id)
        return tuple(requeued)

    def requeue(self, batch_id: str) -> BatchRecord:
        """Put one batch back in the queue, whatever it was doing — the
        explicit re-entry for a batch a person has finished with (a legacy
        `review` from before the rows stage) or one a crash left behind."""
        record = set_status(batch_id, BatchRecord.STATUS_PENDING, self.paths.registry_dir)
        self.write_line(f"requeue: {record.batch_id} — back in the queue")
        return record

    def _pass_alive(self, record: BatchRecord, now: datetime) -> bool:
        """Whether the record's processing pass may still be running.

        Bound, the pass's job lease decides: a live lease is a live pass, and
        an expired one is a killed pass whose job the resync returns to pending.
        Unbound, the registry record is the fallback: on this host the pass's
        own process decides (a pid that is gone is a dead pass, however recent
        the stamp); a stamp from another host — or with no host, from before
        the stamp — is judged by the grace period."""
        if self.jobs is not None:
            return self.jobs.alive(record.batch_id, now=now.isoformat())
        if not record.started_at:
            return False  # no stamp: no live pass wrote it
        if record.started_host == self._host:
            return bool(record.started_pid) and _pid_alive(record.started_pid)
        try:
            started = datetime.fromisoformat(record.started_at)
        except ValueError:
            return False  # an unreadable stamp is no evidence of a live pass
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        return (now - started).total_seconds() < self._stale_after

    def watch(self, resync: float = 600.0, *, debounce_ms: int = 800) -> None:
        """The long-running mode: a file change is a trigger, a periodic
        resync is the safety net.

        Every change under the scan area, the registry or the work tree maps
        to the batch it concerns; that batch is reconciled then. A batch
        already in flight is skipped — so the reconciler's own writes never
        feed back into it — and the plan only ever contains missing stages. A
        change to the scan area runs the pickup first, so a new pile is
        registered before it is reconciled. A quiet ``resync`` interval is a
        full sweep, which corrects a missed event, a restart or a lost
        marker."""
        roots = (self.paths.scan_area, self.paths.registry_dir, self.paths.work_dir)
        self.write_line(
            f"worker: watching {', '.join(str(root) for root in roots)} — a resync every {resync:g}s (Ctrl-C stops)"
        )
        self._resync()
        events = watch(
            *roots,
            debounce=debounce_ms,
            step=2000,  # a tick every 2 s: an empty set is the resync's clock
            yield_on_timeout=True,
            rust_timeout=5000,
        )
        last_resync = time.monotonic()
        for changes in events:
            if not changes:
                if time.monotonic() - last_resync >= resync:
                    self._resync()
                    last_resync = time.monotonic()
                continue
            concerns = self._batch_ids(changes)
            batch_ids, scan_touched = concerns.batches, concerns.scan_touched
            if scan_touched:
                new_piles = {
                    result.path.resolve() for result in self.pickup() if result.outcome != "already-registered"
                }
                for record in list_batches(self.paths.registry_dir):
                    if record.path.resolve() in new_piles:
                        batch_ids.add(record.batch_id)
            for batch_id in sorted(batch_ids):
                if batch_id in self._inflight:
                    continue
                failure = self._reconcile_one(batch_id)
                if failure is not None:
                    self.write_line(f"worker: {batch_id} FAILED — {failure}")

    def _resync(self) -> None:
        """A full sweep — the safety net a missed event, a restart or a lost
        marker is corrected by."""
        report = self.sweep()
        self.write_line(
            f"worker: resync — {len(report.adoptions)} pile(s) seen, "
            f"{len(report.processed)} batch(es) had work, {len(report.failed)} failed"
        )

    def _reconcile_one(self, batch_id: str) -> str | None:
        """Reconcile one batch from an event, skipping it while it is already
        being run (the self-write suppression). Returns a failure's reason for
        the watch loop to report; None when there was nothing to do or it ran."""
        records = {record.batch_id: record for record in list_batches(self.paths.registry_dir)}
        record = records.get(batch_id)
        if record is None or self._pass_alive(record, self._now()):
            return None  # a batch whose record is gone, or one a live pass already holds
        self._inflight.add(batch_id)
        try:
            _ = self.reconciler.run(record)
        except Exception as exc:  # one batch's failure never holds the queue, and is never retried here
            return f"{type(exc).__name__}: {exc}"
        finally:
            self._inflight.discard(batch_id)
        return None

    def _batch_ids(self, changes: set[tuple[Change, str]]) -> BatchConcerns:
        """The batches a set of file changes concerns, and whether the scan
        area was touched (a new pile needs the pickup before a batch id
        exists)."""
        batches: set[str] = set()
        scan_touched = False
        scan = self.paths.scan_area.resolve()
        work = self.paths.work_dir.resolve()
        registry = self.paths.registry_dir.resolve()
        for _change, raw in changes:
            path = Path(raw).resolve()
            if path.is_relative_to(work):
                parts = path.relative_to(work).parts
                if parts:
                    batches.add(parts[0])
            elif path.is_relative_to(registry) and path.suffix == ".json":
                batch_id = VERSION_SUFFIX.sub(".json", path.name)[: -len(".json")]
                try:
                    _ = load_batch(batch_id, self.paths.registry_dir)
                except RegistryError:
                    continue
                batches.add(batch_id)
            elif path.is_relative_to(scan):
                scan_touched = True
        return BatchConcerns(batches, scan_touched)
