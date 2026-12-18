"""The sync agent: pull the outbox, apply through the service, publish."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from loft.app.api.local_service import LocalService
from loft.app.api.remote_outbox import RemoteOutbox
from loft.app.api.sync_report import SyncReport


class SyncAgent:
    """Drain the Worker's immutable outbox through the laptop's service seam.

    Each command is applied idempotently (the local `command/applied` marker
    turns a replay into a no-op), its terminal result is posted back to D1,
    and only then is the local applied_through cursor advanced. A crash at any
    point therefore replays safely; the remote pull is the permanent log."""

    def __init__(
        self,
        outbox: RemoteOutbox,
        service: LocalService,
        publish: Callable[[], Any] | None = None,
    ) -> None:
        self.outbox: RemoteOutbox = outbox
        self.service: LocalService = service
        self.publish: Callable[[], Any] | None = publish

    def drain(self) -> SyncReport:
        """Apply every command after the cursor, then publish if anything applied."""
        cursor = self.service.cursor()
        applied = parked = rejected = 0
        for command in self.outbox.commands(cursor):
            outcome = self.service.apply(command)
            self.outbox.result(command.command_id, outcome.outcome, outcome.reason)
            self.service.advance(command.seq)
            if outcome.outcome == "applied":
                applied += 1
            elif outcome.outcome == "parked":
                parked += 1
            else:
                rejected += 1
        report = SyncReport(applied=applied, parked=parked, rejected=rejected)
        if report.applied and self.publish is not None:
            self.publish()
        return report
