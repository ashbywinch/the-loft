"""FieldMerge — the three-way restore of one record's payload.

Withdrawing a change restores the payload from before it, but a later change
may have edited the same record. The merge compares three payloads — before
(`prior`), the bad change's (`bad`) and the entity's last (`current`) — and
restores only the fields the bad change touched. A field a later change also
touched is a conflict: the caller refuses without `--force`, and with it the
prior value wins and the field is recorded.

Fields are compared whole: a nested object (an item's `item`, a person's
`basis`) is one field, because a deep merge would need each record's own
semantics. `version` is the log's token, never a field.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_MISSING: Any = object()


@dataclass(frozen=True)
class MergeOutcome:
    """The restored payload and the fields a later change also touched."""

    restored: dict[str, Any]
    conflicts: tuple[str, ...]


class FieldMerge:
    """One record's payload, before, wrong and now — restored field by field."""

    # lucidlint: ignore record-shape each payload is its own kind's JSON wire; no one shape spans them
    def __init__(self, prior: dict[str, Any], bad: dict[str, Any], current: dict[str, Any]) -> None:
        self.prior: dict[str, Any] = prior
        self.bad: dict[str, Any] = bad
        self.current: dict[str, Any] = current

    def restore(self) -> MergeOutcome:
        """The current payload with the bad change's fields back at their prior
        value, plus the fields a later change had already moved."""
        restored = dict(self.current)
        conflicts: list[str] = []
        for field in sorted(set(self.prior) | set(self.bad) | set(self.current)):
            if field == "version":
                continue
            before = self.prior.get(field, _MISSING)
            wrong = self.bad.get(field, _MISSING)
            now = self.current.get(field, _MISSING)
            if wrong == before:
                continue  # the bad change did not touch this field
            if now == before:
                continue  # the value is already the one the restore would write
            if now != wrong:
                conflicts.append(field)  # a later change moved it too
            if before is _MISSING:
                restored.pop(field, None)
            else:
                restored[field] = before
        return MergeOutcome(restored=restored, conflicts=tuple(conflicts))
