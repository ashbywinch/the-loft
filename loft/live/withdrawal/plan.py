"""The withdrawal plan — what each entity the target touched needs.

The classification is a read of the log alone (TECHSPEC/05 §18.7): an entity
with no event before the target was created by it; one with a prior payload is
restored; a merge is compensated by its own unmerge. A created record is
tombstoned only where the kind has a tombstone — the identity and item records,
and a document — and the tombstoned record lists the links later changes made
to it in `needs_attention`; those links are the projections' read, not the
log's. A created batch, page, session, claim or job is a finding naming the
path that recovers it, because those readers have no state that hides a record.

A later edit to a field the restore would overwrite is a conflict unless the
operator forces it.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import Any, ClassVar

from loft.live.document_row import DocumentPayload
from loft.live.identity.merge import MergePayload
from loft.live.items import ItemPayload, item_payload
from loft.live.tables import EventsTable
from loft.live.withdrawal.compensation import Compensation
from loft.live.withdrawal.dependents import Dependents
from loft.live.withdrawal.field_merge import FieldMerge
from loft.records.records import Item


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
        tombstoned: list[EntityRef] = []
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
                    findings.append(_no_tombstone(ref))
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
                tombstoned.append(ref)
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
        removed = frozenset(
            (compensation.entity_kind, compensation.entity_id)
            for compensation in compensations
            if compensation.event_type == "deleted"
        )
        dependents = Dependents(events.connection)
        for ref in tombstoned:
            needs.extend(dependents.of(ref.entity_kind, ref.entity_id, exclude=removed))
        return cls(
            compensations=tuple(compensations),
            needs_attention=tuple(needs),
            findings=tuple(findings),
            affected_change_ids=tuple(dict.fromkeys(str(event["change_id"]) for event in targets)),
        )


def _no_tombstone(ref: EntityRef) -> str:
    """The refusal for a created kind with no tombstone: name the record and
    the path that recovers it. A page or batch is re-run through the pipeline,
    never deleted (TECHSPEC/03 §16.14.2)."""
    if ref.entity_kind == "batch":
        return (
            f"batch {ref.entity_id} was created by the change and has no tombstone — "
            f're-run it: make pipeline ARGS="process {ref.entity_id}"'
        )
    if ref.entity_kind == "page":
        batch_id = ref.entity_id.split("/", 1)[0]
        return (
            f"page {ref.entity_id} was created by the change and has no tombstone — "
            f're-run its batch: make pipeline ARGS="process {batch_id}"'
        )
    return f"{ref.entity_kind} {ref.entity_id} was created by the change and has no tombstone yet"


def _unmerge(ref: EntityRef, merge: Any, history: Sequence[Any], findings: list[str]) -> Compensation | None:
    """The compensation for a merge: an `unmerged` event that drops the alias
    and restores the record the loser held before it. A merge with later edits,
    or one whose prior state is itself a merge, is a finding: the record has
    moved in a way this rule cannot put back."""
    if [event for event in history if event["seq"] > merge["seq"]]:
        findings.append(f"a merge on {ref.entity_kind} {ref.entity_id} has later edits")
        return None
    prior = [event for event in history if event["seq"] < merge["seq"]]
    if not prior or prior[-1]["event_type"] in ("merged", "unmerged"):
        findings.append(f"a merge on {ref.entity_kind} {ref.entity_id} has no record before it")
        return None
    note = MergePayload.from_dict(json.loads(str(merge["payload"])))
    payload = MergePayload(
        record=json.loads(str(prior[-1]["payload"])),
        merged_into=note.merged_into,
        by=note.by,
    )
    return Compensation(
        entity_kind=ref.entity_kind,
        entity_id=ref.entity_id,
        event_type="unmerged",
        entity_version=_next_version(merge),
        payload=payload.to_json(),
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
