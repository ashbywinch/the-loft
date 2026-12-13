"""One identity collection's read half and write half (TECHSPEC/08 §19.4).

The `Collection` is the same for every kind: reads go through the connection,
writes go through a `Change`'s event append and then the row upsert. The kind
supplies what differs — the rows, the id, the child entries — so nothing here
names a particular collection.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from typing import Any

from loft.live.aliases import Aliases
from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.identity.kind import Kind
from loft.live.identity.merge import Merge, MergePayload, merge_record
from loft.live.identity_map import BasisKinds, basis_after
from loft.live.person_row import RowPosition
from loft.live.tables import Table


class Collection:
    """One identity collection on a connection (read) or a change (write)."""

    table: Table

    def __init__(self, connection: sqlite3.Connection, kind: Kind, change: Any | None = None) -> None:
        self.connection: sqlite3.Connection = connection
        self.kind: Kind = kind
        self.table = kind.gateway(connection)
        self.aliases: Aliases = Aliases(connection)
        self.change: Any | None = change

    def get(self, entity_id: str) -> Any | None:
        row = self.table.select(entity_id)
        return None if row is None else self.kind.from_row(row)

    def all(self) -> tuple[Any, ...]:
        """Every current record in the archive's own order — the create
        sequence, so a supersede keeps its position (B1's compatibility export
        preserves the curated order). A merged-away id resolves to its
        survivor and is not listed."""
        losers = self.aliases.losers(self.kind.entity_kind)
        records = (self.kind.from_row(row) for row in self.table.all_ordered_by_event(self.kind.entity_kind))
        return tuple(record for record in records if self.kind.record_id_of(record) not in losers)

    def require(self, entity_id: str) -> Any:
        record = self.get(entity_id)
        if record is None:
            raise NotFound(f"no {self.kind.name[:-1]} {entity_id}")
        return record

    def save(self, record: Any, base: int | None = None) -> Any:
        if self.change is None:
            raise Conflict(f"{self.kind.name}.save needs a change")
        entity_id = self.kind.record_id_of(record)
        current = self.get(entity_id)
        if base is None:
            if current is not None:
                raise Conflict(f"{self.kind.name[:-1]} {entity_id} exists")
            event_type = "created"
            version = 1
        else:
            if current is None:
                raise NotFound(f"no {self.kind.name[:-1]} {entity_id}")
            if current.version != base:
                raise StaleVersion(current=current, base=base)
            event_type = "superseded"
            version = base + 1
        saved = replace(record, version=version)
        self._advance(
            saved,
            event_type,
            json.dumps(saved.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False),
            base=base,
        )
        return saved

    def merge(self, loser_id: str, survivor_id: str, by: str) -> Any:
        """Merge one record id into another: a `merged` event names the
        survivor and the alias redirects the loser. The loser's row stays for
        the log; readers resolve it away through `aliases`."""
        if loser_id == survivor_id:
            raise Conflict("a record cannot merge into itself")
        survivor = self.require(survivor_id)
        loser = self.require(loser_id)
        merge_record(
            self.aliases,
            Merge(entity_kind=self.kind.entity_kind, loser=loser, loser_id=loser_id, survivor_id=survivor_id, by=by),
            self._write_merged,
        )
        return survivor

    def project(self, record: Any, *, version: int, position: RowPosition) -> None:
        """Write one replayed event's record — the rebuild's write, no event."""
        entity_id = self.kind.record_id_of(record)
        current = self.get(entity_id)
        self._write(replace(record, version=version), position, current.version if current is not None else None)

    def promote(self, entity_id: str) -> Any:
        """A proposal the review confirmed: the record drops ``proposed``."""
        return self._end_proposal(entity_id, "confirmed", confirm_basis=True)

    def reject(self, entity_id: str) -> Any:
        """End a proposal: the row stays marked ``rejected`` (terminal)."""
        return self._end_proposal(entity_id, "rejected")

    def delete(self, entity_id: str) -> None:
        """Remove the record from the projection; the log keeps the event."""
        current = self.require(entity_id)
        self._change().append(
            entity_kind=self.kind.entity_kind,
            entity_id=entity_id,
            event_type="deleted",
            entity_version=current.version + 1,
            payload=json.dumps(current.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False),
        )
        self.kind.delete(self.connection, entity_id)

    @staticmethod
    def status(record: Any) -> str:
        """The record's disposition — a missing status is an asserted record."""
        return str(record.to_dict().get("status", "confirmed"))

    def _require_proposal(self, entity_id: str) -> Any:
        """The record, when it is still a proposal — the review verbs' shared guard."""
        current = self.require(entity_id)
        if self.status(current) != "proposed":
            raise Conflict(f"{self.kind.name[:-1]} {entity_id} is {self.status(current)}, not a proposal")
        return current

    def _end_proposal(self, entity_id: str, status: str, *, confirm_basis: bool = False) -> Any:
        """End a proposal by superseding it at its own version — the one path
        both ending verbs take, so the guard and the version rule cannot drift."""
        current = self._require_proposal(entity_id)
        return self.save(self._with_status(current, status, confirm_basis=confirm_basis), base=current.version)

    def _with_status(self, record: Any, status: str, *, confirm_basis: bool = False) -> Any:
        raw = record.to_dict()
        raw["status"] = status
        if confirm_basis and raw.get("basis"):
            # a confirmed proposal is the reviewer's knowledge, never the
            # migration's default recollection rendered as estimated
            raw["basis"] = basis_after(raw["basis"], BasisKinds.KNOWN)
        return replace(self.kind.from_payload(raw), version=record.version)

    def _change(self) -> Any:
        if self.change is None:
            raise Conflict(f"{self.kind.name} needs a change")
        return self.change

    def _write_merged(self, record: Any, payload: MergePayload) -> int:
        """The merge verb's write: the loser's row at its next version."""
        merged = replace(record, version=record.version + 1)
        return int(self._advance(merged, "merged", payload.to_json(), base=record.version)["seq"])

    def _advance(self, record: Any, event_type: str, payload: str, *, base: int | None) -> Any:
        """Append one event for the record as it stands and write its row."""
        event = self._change().append(
            entity_kind=self.kind.entity_kind,
            entity_id=self.kind.record_id_of(record),
            event_type=event_type,
            entity_version=record.version,
            payload=payload,
        )
        self._write(record, RowPosition(record.version, event["event_no"], event["seq"], event["recorded_at"]), base)
        return event

    def _write(self, record: Any, position: RowPosition, base: int | None) -> None:
        if not self.table.upsert(self.kind.to_values(record, position), base=base):
            current = self.get(self.kind.record_id_of(record))
            raise StaleVersion(current=current, base=base)
        if self.kind.children is not None:
            self.kind.children.write(self.connection, record)
