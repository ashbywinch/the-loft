"""The reconciler: what a batch still needs, and only that.

The machine stages are idempotent and their artefacts are their own markers, so
"what does this batch need?" is a question the filesystem answers.
`pipeline/stage_table.py` owns the stage order and the gap checks; this module
turns them into the operator's two operations for one batch: `plan_batch`
(report the gap) and `run` (complete it, journalling each outcome).

This module has no loop of its own: the triggers are `Worker.watch`
(`pipeline/worker.py`). A filesystem change under `work/`, the registry or the
scan area maps to the batch it concerns and `Reconciler.run` is called then (a
batch already in flight is skipped — the self-write suppression: the
reconciler's own writes do not feed back into it); a periodic resync calls it
for every batch, so a missed event, a restart or a stage whose marker was lost
is corrected. Planning is a handful of `stat`s per page — no model call — so
the resync is cheap."""

from __future__ import annotations

from pipeline.reconcile.journal_event import JournalEvent
from pipeline.reconcile.plan import Plan
from pipeline.reconcile.plan_for import plan_for
from pipeline.reconcile.reconciler import Reconciler
from pipeline.reconcile.run_journal import RunJournal

__all__ = ["RunJournal", "JournalEvent", "Plan", "plan_for", "Reconciler"]
