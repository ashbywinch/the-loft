"""The withdrawal plan — what each entity the change touched needs.

The classification is a read of the log alone (TECHSPEC/05 §18.7): an entity
with no event before the change was created by it and is tombstoned; one with a
prior payload is restored; a merge and a kind without a compensation are
findings; a later edit to a field the restore would overwrite is a conflict
unless the operator forces it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, ClassVar

from loft.live.items import ItemPayload, item_payload
from loft.live.tables import EventsTable
from loft.live.withdrawal.compensation import Compensation
from loft.live.withdrawal.field_merge import FieldMerge
from tools.records import Item


@dataclass(frozen=True)
class EntityRef:
    """One entity a change wrote: its kind and its id."""

    entity_kind: str
    entity_id: str


@dataclass(frozen=True)
class WithdrawalPlan:
    """The compensation events, the operator's open items, and the refusals."""

    # the kinds a change can be withdrawn from; the rest need a tombstone of
    # their own before a created record can be undone
    SUPPORTED_KINDS: ClassVar[tuple[str, ...]] = ("person", "place", "org", "theme", "relationship", "item")

    compensations: tuple[Compensation, ...]
    needs_attention: tuple[str, ...]
    findings: tuple[str, ...]

    @classmethod
    def of_change(cls, events: EventsTable, change_id: str, *, force: bool) -> WithdrawalPlan:
        """Classify every entity the change wrote, oldest first."""
        compensations: list[Compensation] = []
        needs: list[str] = []
        findings: list[str] = []
        for ref in _touched(events.for_change(change_id)):
            if ref.entity_kind == "command":
                continue  # the command did apply; its effect is what the events undo
            history = events.for_entity(ref.entity_kind, ref.entity_id)
            bad = [event for event in history if event["change_id"] == change_id]
            first, last, current = bad[0], bad[-1], history[-1]
            if any(event["event_type"] in ("merged", "unmerged") for event in bad):
                findings.append(f"a merge on {ref.entity_kind} {ref.entity_id} needs its own withdrawal")
                continue
            if ref.entity_kind not in cls.SUPPORTED_KINDS:
                findings.append(f"{ref.entity_kind} {ref.entity_id} has no withdrawal yet")
                continue
            if current["event_type"] == "deleted" and current["change_id"] != change_id:
                continue  # a later change has already removed it
            prior = [event for event in history if event["seq"] < first["seq"]]
            if not prior or prior[-1]["event_type"] == "deleted":
                compensations.append(
                    Compensation(
                        entity_kind=ref.entity_kind,
                        entity_id=ref.entity_id,
                        event_type="deleted",
                        entity_version=_next_version(current),
                        payload=_tombstone(ref.entity_kind, str(current["payload"])),
                    )
                )
                continue
            payload = str(prior[-1]["payload"])
            if last["seq"] != current["seq"]:
                outcome = FieldMerge(
                    json.loads(payload), json.loads(last["payload"]), json.loads(current["payload"])
                ).restore()
                fields = (f"{ref.entity_kind}:{ref.entity_id}:{field}" for field in outcome.conflicts)
                if outcome.conflicts and not force:
                    findings.extend(fields)
                    continue
                needs.extend(fields)
                payload = json.dumps(outcome.restored, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            compensations.append(
                Compensation(
                    entity_kind=ref.entity_kind,
                    entity_id=ref.entity_id,
                    event_type="superseded",
                    entity_version=_next_version(current),
                    payload=payload,
                )
            )
        return cls(
            compensations=tuple(compensations),
            needs_attention=tuple(needs),
            findings=tuple(findings),
        )


def _touched(events: list[Any]) -> list[EntityRef]:
    """The distinct entities a change wrote, in the order it first wrote them."""
    found: list[EntityRef] = []
    seen: set[tuple[str, str]] = set()
    for event in events:
        key = (str(event["entity_kind"]), str(event["entity_id"]))
        if key not in seen:
            seen.add(key)
            found.append(EntityRef(entity_kind=key[0], entity_id=key[1]))
    return found


def _next_version(current: Any) -> int | None:
    version = current["entity_version"]
    return None if version is None else int(version) + 1


def _tombstone(entity_kind: str, payload: str) -> str:
    """The payload that removes the record: a minimal tombstone for an item (its
    payload carries no state of its own), the current payload for the rest
    (their fold deletes the row on `deleted`)."""
    if entity_kind != "item":
        return payload
    record = ItemPayload.from_dict(json.loads(payload))
    raw = record.item.to_dict()
    # lucidlint: ignore record-shape the item tombstone wire; Item.from_dict is the validating seam
    tombstone = Item.from_dict(
        {
            "id": raw["id"],
            "type": raw["type"],
            "title": str(raw.get("title", "")),
            "status": "deleted",
            "reason": "the change was withdrawn",
        }
    )
    return item_payload(tombstone, (), ())
