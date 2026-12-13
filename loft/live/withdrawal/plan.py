"""The withdrawal plan — what each entity the target touched needs.

The classification is a read of the log alone (TECHSPEC/05 §18.7): an entity
with no event before the target was created by it; one with a prior payload is
restored; a merge is a finding. A created record is tombstoned only where the
kind has a tombstone — the identity and item records, and a document — and a
created batch, page, session, claim or job is a finding, because those readers
have no state that hides a record.

A later edit to a field the restore would overwrite is a conflict unless the
operator forces it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any, ClassVar

from loft.live.document_row import DocumentPayload
from loft.live.items import ItemPayload, item_payload
from loft.live.people.merge_payload import MergePayload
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

    # the kinds a created record can be removed from; the rest have no state a
    # reader filters, so a created one is refused rather than left half-undone
    TOMBSTONE_KINDS: ClassVar[tuple[str, ...]] = (
        "person",
        "place",
        "org",
        "theme",
        "relationship",
        "item",
        "document",
    )

    compensations: tuple[Compensation, ...]
    needs_attention: tuple[str, ...]
    findings: tuple[str, ...]
    affected_change_ids: tuple[str, ...]

    @classmethod
    def of_change(cls, events: EventsTable, change_id: str, *, force: bool) -> WithdrawalPlan:
        """Classify every entity one change wrote, oldest first."""
        targets = events.for_change(change_id)
        return cls._of(events, targets, lambda event: event["change_id"] == change_id, force=force)

    @classmethod
    def of_release(cls, events: EventsTable, app_version: str, *, force: bool) -> WithdrawalPlan:
        """Classify every entity one build's events touched, oldest first."""
        targets = events.for_release(app_version)
        return cls._of(events, targets, lambda event: str(event["app_version"]) == app_version, force=force)

    @classmethod
    def _of(
        cls,
        events: EventsTable,
        targets: Sequence[Any],
        is_target: Callable[[Any], bool],
        *,
        force: bool,
    ) -> WithdrawalPlan:
        compensations: list[Compensation] = []
        needs: list[str] = []
        findings: list[str] = []
        for ref in _touched(targets):
            if ref.entity_kind == "command":
                continue  # the command did apply; its effect is what the events undo
            history = events.for_entity(ref.entity_kind, ref.entity_id)
            bad = [event for event in history if is_target(event)]
            if not bad:
                continue
            first, last, current = bad[0], bad[-1], history[-1]
            if bad[-1]["event_type"] == "merged":
                compensation = _unmerge(ref, bad[-1], history, findings)
                if compensation is not None:
                    compensations.append(compensation)
                continue
            if any(event["event_type"] in ("merged", "unmerged") for event in bad):
                findings.append(f"an unmerge on {ref.entity_kind} {ref.entity_id} is not withdrawn yet")
                continue
            if current["event_type"] == "deleted" and not is_target(current):
                continue  # a later change has already removed it
            prior = [event for event in history if event["seq"] < first["seq"]]
            if not prior or prior[-1]["event_type"] == "deleted":
                if ref.entity_kind not in cls.TOMBSTONE_KINDS:
                    findings.append(
                        f"{ref.entity_kind} {ref.entity_id} was created by the change and has no tombstone yet"
                    )
                    continue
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
            affected_change_ids=tuple(dict.fromkeys(str(event["change_id"]) for event in targets)),
        )


def _unmerge(ref: EntityRef, merge: Any, history: Sequence[Any], findings: list[str]) -> Compensation | None:
    """The compensation for a merge: an `unmerged` event that drops the alias
    and restores the loser's own record. A merge with later edits, or one whose
    prior state is itself a merge, is a finding: the record and the edges have
    moved in ways this rule cannot put back."""
    if ref.entity_kind != "person":
        findings.append(f"a merge on {ref.entity_kind} {ref.entity_id} is not a person merge")
        return None
    if [event for event in history if event["seq"] > merge["seq"]]:
        findings.append(f"a merge on person {ref.entity_id} has later edits")
        return None
    prior = [event for event in history if event["seq"] < merge["seq"]]
    if not prior or prior[-1]["event_type"] in ("merged", "unmerged"):
        findings.append(f"a merge on person {ref.entity_id} has no record before it")
        return None
    note = json.loads(str(merge["payload"]))
    payload = MergePayload(
        person=json.loads(str(prior[-1]["payload"])),
        merged_into=str(note["merged_into"]),
        by=str(note["by"]),
    )
    return Compensation(
        entity_kind="person",
        entity_id=ref.entity_id,
        event_type="unmerged",
        entity_version=_next_version(merge),
        payload=json.dumps(payload.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False),
    )


def _touched(events: Sequence[Any]) -> list[EntityRef]:
    """The distinct entities a set of events wrote, in first-written order."""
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
    """The payload that removes the record: a minimal tombstone for an item and
    a document (their payload carries the state), the current payload for the
    rest (their fold deletes the row on `deleted`)."""
    if entity_kind == "item":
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
    if entity_kind == "document":
        document = DocumentPayload.from_dict(json.loads(payload))
        removed = DocumentPayload(replace(document.document, status="deleted"), ())
        return json.dumps(removed.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return payload
