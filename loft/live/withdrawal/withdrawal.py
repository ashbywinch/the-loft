"""Withdrawal — the audit record of a change that was compensated away.

One row in `withdrawals` and one `withdrawn` event carry the same facts: what
was withdrawn, which changes compensated it, the reason, and the entities the
operator must look at (a forced overwrite, or a record with no compensation
yet). The bad changes stay in the log; this record is the marker that says a
later change undid them (TECHSPEC/05 §18.7).
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from typing import Any, ClassVar

from loft.live.tables import WithdrawalsTable


@dataclass(frozen=True)
class Withdrawal:
    """One withdrawal: its target, its compensation change and its open items."""

    TARGET_KINDS: ClassVar[tuple[str, ...]] = ("change", "release", "event")

    withdrawal_id: str
    target_kind: str
    target_ref: str
    affected_change_ids: tuple[str, ...]
    compensation_change_id: str
    needs_attention: tuple[str, ...]
    reason: str
    at: str
    event_seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        """The record as the event payload and the row carry it."""
        return {
            "withdrawal_id": self.withdrawal_id,
            "target_kind": self.target_kind,
            "target_ref": self.target_ref,
            "affected_change_ids": list(self.affected_change_ids),
            "compensation_change_id": self.compensation_change_id,
            "needs_attention": list(self.needs_attention),
            "reason": self.reason,
            "at": self.at,
        }

    def payload_json(self) -> str:
        """The event payload — the record without its own row's sequence."""
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Withdrawal:
        return cls(
            withdrawal_id=str(row["withdrawal_id"]),
            target_kind=str(row["target_kind"]),
            target_ref=str(row["target_ref"]),
            affected_change_ids=tuple(json.loads(row["affected_change_ids"])),
            compensation_change_id=str(row["compensation_change_id"]),
            needs_attention=tuple(json.loads(row["needs_attention"] or "[]")),
            reason=str(row["reason"]),
            at=str(row["at"]),
            event_seq=int(row["event_seq"]),
        )

    @classmethod
    def from_payload(cls, payload: str, *, event_seq: int) -> Withdrawal:
        """The marker a `withdrawn` event carries, with its own row's sequence."""
        raw = json.loads(payload)
        return cls(
            withdrawal_id=str(raw["withdrawal_id"]),
            target_kind=str(raw["target_kind"]),
            target_ref=str(raw["target_ref"]),
            affected_change_ids=tuple(raw["affected_change_ids"]),
            compensation_change_id=str(raw["compensation_change_id"]),
            needs_attention=tuple(raw.get("needs_attention") or ()),
            reason=str(raw["reason"]),
            at=str(raw["at"]),
            event_seq=event_seq,
        )

    def row(self) -> tuple[Any, ...]:
        """The row's values, in `withdrawals`' column order."""
        # lucidlint: ignore record-shape the withdrawal row wire; the keys are the table's columns
        raw = {
            "withdrawal_id": self.withdrawal_id,
            "target_kind": self.target_kind,
            "target_ref": self.target_ref,
            "affected_change_ids": json.dumps(list(self.affected_change_ids)),
            "compensation_change_id": self.compensation_change_id,
            "needs_attention": json.dumps(list(self.needs_attention)) if self.needs_attention else None,
            "reason": self.reason,
            "at": self.at,
            "event_seq": self.event_seq,
        }
        return tuple(raw[column] for column in WithdrawalsTable.COLUMNS)
