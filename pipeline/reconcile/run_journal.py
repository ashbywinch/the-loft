"""RunJournal."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pipeline.reconcile.journal_event import JournalEvent

if TYPE_CHECKING:
    from pipeline.reconcile.reconciler import Reconciler


class RunJournal:
    """One batch run's log lines and journal entries — the callbacks the stage
    loop calls, not closures over the run's locals."""

    def __init__(self, reconciler: Reconciler, batch_id: str) -> None:
        self.reconciler: Reconciler = reconciler
        self.batch_id: str = batch_id
        self.done: list[str] = []

    def announce(self, name: str, reason: str) -> None:
        self.reconciler.write_line(f"  {reason}")
        self.reconciler._journal(self.batch_id, JournalEvent(stage=name, action="run", reason=reason))

    def finished(self, name: str, duration_ms: int) -> None:
        self.done.append(name)
        self.reconciler._journal(self.batch_id, JournalEvent(stage=name, action="done", duration_ms=duration_ms))
