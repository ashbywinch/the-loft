"""The relationships collection: one edge's row mapping — and its id.

A relationship has no id of its own: it is the two ends and the kind, so its
id is computed from the record (`relationship_id`), and everything that needs
to address an edge — the store, the import, the merge — asks the same function.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from typing import Any

from loft.live.identity.json_column import json_column
from loft.live.identity.kind import Kind
from loft.live.person_row import RowPosition
from tools.records import Relationship


def relationship_id(record: Relationship) -> str:
    """The edge's stable id — its two ends and its kind."""
    return f"rel-{record.a}-{record.b}-{record.kind}"


def _values(record: Relationship, position: RowPosition) -> tuple[Any, ...]:
    return (
        relationship_id(record),
        "person",
        record.a,
        "person",
        record.b,
        record.kind,
        record.label_a,
        record.label_b,
        json_column(record.date.to_dict() if record.date is not None else None),
        None,
        record.status,
        position.version,
        position.event_no,
        position.event_seq,
        position.updated_at,
    )


def _row(row: sqlite3.Row) -> Relationship:
    # lucidlint: ignore record-shape the _row row wire; the keys are the table's columns
    raw: dict[str, Any] = {
        "a": row["a_id"],
        "b": row["b_id"],
        "kind": row["kind"],
        "label_a": row["label_a"] or "",
        "label_b": row["label_b"] or "",
    }
    if row["date_json"]:
        raw["date"] = json.loads(row["date_json"])
    if row["status"] is not None:
        raw["status"] = row["status"]
    return replace(Relationship.from_dict(raw), version=row["version"])


RELATIONSHIP = Kind(
    name="relationships",
    table="relationships",
    id_column="relationship_id",
    columns=(
        "relationship_id",
        "a_kind",
        "a_id",
        "b_kind",
        "b_id",
        "kind",
        "label_a",
        "label_b",
        "date_json",
        "basis_json",
        "status",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    ),
    id_of=relationship_id,
    to_values=_values,
    from_row=_row,
    entity_kind="relationship",
    from_payload=Relationship.from_dict,
)
