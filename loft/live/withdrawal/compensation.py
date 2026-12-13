"""Compensation — one event a withdrawal appends to undo one entity's state.

A compensation is a normal event later in the log: `deleted` tombstones a
record the bad change created, `superseded` carries the payload from before the
change (or the field-level merge with a later edit). The fold needs no special
case — the compensation is simply the entity's last event.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Compensation:
    """One entity's compensating event: its kind, its event type and payload."""

    entity_kind: str
    entity_id: str
    event_type: str
    entity_version: int | None
    payload: str
