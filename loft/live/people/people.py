"""People."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from loft.live import person_row
from loft.live.aliases import Aliases
from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.identity import relationship_id
from loft.live.identity.merge import Merge, MergePayload, merge_record
from loft.live.identity_map import BasisKinds, basis_after, renders_estimated
from loft.live.repository import Repository
from loft.live.tables import PeopleTable
from loft.records.gone_person import GonePerson
from loft.records.records import Person

if TYPE_CHECKING:
    from loft.live.change import Change


# TECHSPEC/08 §19.6: a new entity kind is a repository on Change — this one
# reads through the store and writes only inside the change (§19.4). The two
# halves are one collection by design; splitting them would move the
# repository's read and write paths between two objects and make callers
# choose the seam.
# lucidlint: ignore latent-class TECHSPEC §19.6 one repository per entity family
class People(Repository[Person]):
    """The person collection: read through the store, write through a change."""

    PROJECTION = person_row.PersonProjection
    KIND = "person"

    def __init__(self, connection: sqlite3.Connection, change: Change | None = None) -> None:
        super().__init__(connection, change)
        self.aliases: Aliases = Aliases(connection)

    def all(self) -> tuple[Person, ...]:
        """Every current person in the archive's own order — the create
        sequence, so a supersede keeps its position (B1's compatibility export
        preserves the curated cast order). A merged-away id resolves to its
        survivor and is not listed."""
        losers = self.aliases.losers(self.KIND)
        people = (self.require(person_id) for person_id in PeopleTable(self.connection).ordered_ids_by_event("person"))
        return tuple(person for person in people if person.id not in losers)

    def save(self, person: Person, base: int | None = None) -> Person:
        """Write a create (base None) or a supersede, version-checked."""
        if self.change is None:
            raise Conflict("people.save needs a change")
        current = self.get(person.id)
        if base is None:
            if current is not None:
                raise Conflict(f"person {person.id} exists")
            event_type = "created"
            version = 1
        else:
            if current is None:
                raise NotFound(f"no person {person.id}")
            if current.version != base:
                raise StaleVersion(current=current, base=base)
            event_type = "superseded"
            version = base + 1
        payload = json.dumps(person.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        event = self.change.append(
            entity_kind="person",
            entity_id=person.id,
            event_type=event_type,
            entity_version=version,
            payload=payload,
        )
        saved = replace(person, version=version)
        self.projection.write(
            saved,
            person_row.RowPosition(
                version=version,
                event_no=event["event_no"],
                event_seq=event["seq"],
                updated_at=event["recorded_at"],
            ),
            base=base,
        )
        return saved

    # -- the identity verbs (TECHSPEC/08 §19.4) -----------------------------

    def confirm(self, person_id: str, relation: str | None = None) -> Person:
        """A proposal the review confirmed: the record keeps its evidence and
        drops ``proposed``. Confirming a confirmed person writes nothing —
        there is no byte-identical version to add."""
        current = self.require(person_id)
        if current.status != "proposed":
            return current
        # the reviewer's word is knowledge/certain; the proposal's evidence
        # (its text/by/when) rides along, never the migration's default
        # recollection basis — a confirmed proposal must not render as estimated
        updated = replace(current, status="confirmed", basis=basis_after(current.basis, BasisKinds.KNOWN))
        if relation:
            updated = replace(updated, relation=relation)
        return self.save(updated, base=current.version)

    def promote(self, person_id: str) -> Person:
        """A queued proposal joins the table as confirmed; a confirmed record
        is a contradiction, never a silent no-op."""
        current = self.require(person_id)
        if current.status != "proposed":
            raise Conflict(f"person {person_id} is {current.status}, not a proposal")
        return self.save(
            replace(current, status="confirmed", basis=basis_after(current.basis, BasisKinds.KNOWN)),
            base=current.version,
        )

    def resolve(self, person_id: str, decision: str, basis: dict[str, str] | None = None) -> Person | GonePerson | None:
        """One review determination, applied to the record as it stands.

        ``attested`` confirms; ``estimated`` confirms with the reviewer's own
        recollection (``estimated`` is a rendering, not a status);
        ``pending`` changes nothing; ``delete`` removes the record and its
        edges. A determination that leaves the record identical writes
        nothing; a determination for an id the table does not hold returns
        None (TECHSPEC/05 §18.2).
        """
        current = self.get(person_id)
        if current is None or current.status == "rejected":
            return current  # a rejected proposal is terminal (TECHSPEC/05 §18.2)
        if decision == "pending":
            return current
        if decision == "delete":
            self.delete(person_id)
            return GonePerson(person_id)
        if decision == "attested":
            if current.status != "proposed" and not renders_estimated(current.basis):
                return current
            return self._save_if_changed(
                current, replace(current, status="confirmed", basis=basis_after(current.basis, BasisKinds.KNOWN))
            )
        if decision == "estimated":
            if basis is None or not str(basis.get("text", "")).strip():
                raise ValueError(f"estimated needs a basis: {person_id}")
            return self._save_if_changed(
                current,
                replace(current, status="confirmed", basis=basis_after(current.basis, BasisKinds.RECOLLECTED, basis)),
            )
        raise ValueError(f"unknown decision: {decision!r}")

    def reject(self, person_id: str) -> Person:
        """End a proposal: the row stays marked ``rejected`` (terminal) and
        its edges end, so no browse or reference resolves it."""
        current = self.require(person_id)
        if current.status != "proposed":
            raise Conflict(f"person {person_id} is {current.status}, not a proposal")
        rejected = replace(current, status="rejected")
        self._write_event(rejected, "rejected")
        self._delete_edges(person_id)
        return rejected

    def delete(self, person_id: str) -> None:
        """Remove the record from the projection — the import review's
        ``delete``. The log keeps the record it deletes; its edges go too."""
        current = self.require(person_id)
        self._write_event(current, "deleted")
        self.projection.delete(person_id)
        self._delete_edges(person_id)

    def merge(self, loser_id: str, survivor_id: str, by: str) -> Person:
        """Merge one person id into another, then move the loser's edges to
        the survivor. The merge itself is the identity verb; only the edges
        are person-specific."""
        if loser_id == survivor_id:
            raise Conflict("a record cannot merge into itself")
        survivor = self.require(survivor_id)
        loser = self.require(loser_id)
        merge_record(
            self.aliases,
            Merge(entity_kind=self.KIND, loser=loser, loser_id=loser_id, survivor_id=survivor_id, by=by),
            self._write_merged,
        )
        self._move_edges(loser_id, survivor_id)
        return survivor

    def _move_edges(self, loser_id: str, survivor_id: str) -> None:
        """A merged person's edges follow the survivor: the old edge ends and
        its re-pointed twin is created in the same change."""
        relationships = self._change().relationships
        for edge in list(relationships.all()):
            if loser_id not in (edge.a, edge.b):
                continue
            moved = replace(
                edge,
                a=survivor_id if edge.a == loser_id else edge.a,
                b=survivor_id if edge.b == loser_id else edge.b,
            )
            relationships.delete(relationship_id(edge))
            relationships.save(moved)

    # lucidlint: ignore record-shape the _write_event wire; the record's to_dict owns it
    def _write_event(self, person: Person, event_type: str, raw: str | None = None) -> dict[str, Any]:
        """One version advance of the person's own state, projected."""
        change = self._change()
        version = person.version + 1
        record = replace(person, version=version)
        payload = (
            json.dumps(record.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            if raw is None
            else raw
        )
        event = change.append(
            entity_kind="person",
            entity_id=person.id,
            event_type=event_type,
            entity_version=version,
            payload=payload,
        )
        self.projection.write(
            record,
            person_row.RowPosition(
                version=version,
                event_no=event["event_no"],
                event_seq=event["seq"],
                updated_at=event["recorded_at"],
            ),
            base=person.version,
        )
        return event

    def _write_merged(self, person: Person, payload: MergePayload) -> int:
        """The merge verb's write: the loser's own row at its next version."""
        return int(self._write_event(person, "merged", raw=payload.to_json())["seq"])

    def _save_if_changed(self, current: Person, updated: Person) -> Person:
        if updated == current:
            return current
        return self.save(updated, base=current.version)

    def _delete_edges(self, person_id: str) -> None:
        change = self._change()
        for edge in change.relationships.all():
            if person_id in (edge.a, edge.b):
                change.relationships.delete(relationship_id(edge))

    def _change(self) -> Change:
        if self.change is None:
            raise Conflict("people needs a change")
        return self.change
