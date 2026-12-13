"""The withdrawals collection — a withdrawal's read seam and its one change.

`store.withdrawals` reads the markers; `change.withdrawals` writes one. The
compensation events, the `withdrawn` event and the `withdrawals` row land in one
transaction; the caller replays the projections afterwards, so the log is the
only thing the write changes. A release withdrawal is the same write with every
change the build made in its affected set.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from loft.live.errors import Conflict, NotFound
from loft.live.errors.withdrawal_refused import WithdrawalRefused
from loft.live.tables import EventsTable, WithdrawalsTable
from loft.live.withdrawal.plan import WithdrawalPlan
from loft.live.withdrawal.withdrawal import Withdrawal

if TYPE_CHECKING:
    from loft.live.change import Change


class Withdrawals:
    """The withdrawal markers: read on the store, written inside one change."""

    def __init__(self, connection: sqlite3.Connection, change: Change | None = None) -> None:
        self.connection: sqlite3.Connection = connection
        self.change: Change | None = change
        self.table: WithdrawalsTable = WithdrawalsTable(connection)
        self.events: EventsTable = EventsTable(connection)

    # -- reads -------------------------------------------------------------

    def all(self) -> tuple[Withdrawal, ...]:
        """Every withdrawal, oldest first."""
        return tuple(Withdrawal.from_row(row) for row in self.table.all_in_rowid_order())

    def for_change(self, change_id: str) -> Withdrawal | None:
        """The marker that already withdrew this change, if any."""
        return next((item for item in self.all() if change_id in item.affected_change_ids), None)

    def for_release(self, app_version: str) -> Withdrawal | None:
        """The marker that already withdrew this build, if any."""
        return next(
            (item for item in self.all() if item.target_kind == "release" and item.target_ref == app_version),
            None,
        )

    # -- writes ------------------------------------------------------------

    def of_change(self, change_id: str, *, reason: str, force: bool = False) -> Withdrawal:
        """Withdraw one change: its compensation events and its marker, together."""
        if not self.events.for_change(change_id):
            raise NotFound(f"no change {change_id}")
        if self.for_change(change_id) is not None:
            raise Conflict(f"change {change_id} is already withdrawn")
        plan = WithdrawalPlan.of_change(self.events, change_id, force=force)
        return self._write("change", change_id, plan, reason)

    def of_release(self, app_version: str, *, reason: str, force: bool = False) -> Withdrawal:
        """Withdraw every change one build made, as one compensation change."""
        if not self.events.for_release(app_version):
            raise NotFound(f"no events from release {app_version}")
        if self.for_release(app_version) is not None:
            raise Conflict(f"release {app_version} is already withdrawn")
        plan = WithdrawalPlan.of_release(self.events, app_version, force=force)
        already = [change_id for change_id in plan.affected_change_ids if self.for_change(change_id) is not None]
        if already:
            raise Conflict(f"change {already[0]} of release {app_version} is already withdrawn")
        return self._write("release", app_version, plan, reason)

    def _write(self, target_kind: str, target_ref: str, plan: WithdrawalPlan, reason: str) -> Withdrawal:
        """Append the compensations and the marker; a finding refuses first."""
        change = self._change()
        if plan.findings:
            raise WithdrawalRefused(plan.findings)
        if not plan.compensations:
            raise Conflict(f"{target_kind} {target_ref} has nothing to withdraw")
        for compensation in plan.compensations:
            change.append(
                entity_kind=compensation.entity_kind,
                entity_id=compensation.entity_id,
                event_type=compensation.event_type,
                entity_version=compensation.entity_version,
                payload=compensation.payload,
            )
        withdrawal = Withdrawal(
            withdrawal_id=f"w-{uuid.uuid4().hex}",
            target_kind=target_kind,
            target_ref=target_ref,
            affected_change_ids=plan.affected_change_ids,
            compensation_change_id=change.change_id,
            needs_attention=plan.needs_attention,
            reason=reason,
            at=datetime.now(UTC).isoformat(),
        )
        event = change.append(
            entity_kind="withdrawal",
            entity_id=withdrawal.withdrawal_id,
            event_type="withdrawn",
            entity_version=None,
            payload=withdrawal.payload_json(),
        )
        saved = replace(withdrawal, event_seq=int(event["seq"]))
        self.table.insert(self._values(saved))
        return saved

    def _values(self, withdrawal: Withdrawal) -> tuple[Any, ...]:
        # lucidlint: ignore record-shape the withdrawal row wire; the keys are the table's columns
        row = {
            "withdrawal_id": withdrawal.withdrawal_id,
            "target_kind": withdrawal.target_kind,
            "target_ref": withdrawal.target_ref,
            "affected_change_ids": json.dumps(list(withdrawal.affected_change_ids)),
            "compensation_change_id": withdrawal.compensation_change_id,
            "needs_attention": json.dumps(list(withdrawal.needs_attention)) if withdrawal.needs_attention else None,
            "reason": withdrawal.reason,
            "at": withdrawal.at,
            "event_seq": withdrawal.event_seq,
        }
        return tuple(row[column] for column in WithdrawalsTable.COLUMNS)

    def _change(self) -> Change:
        change = self.change
        if change is None:
            raise Conflict("a withdrawal needs a change")
        return change
