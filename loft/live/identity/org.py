"""The orgs collection: one organisation's row mapping."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from typing import Any

from loft.live.identity.json_column import json_column
from loft.live.identity.kind import Kind
from loft.live.person_row import RowPosition
from tools.records import Org


def _values(org: Org, position: RowPosition) -> tuple[Any, ...]:
    return (
        org.id,
        org.name,
        org.address,
        org.branch,
        org.note,
        org.status,
        None,
        json_column(list(org.aliases)),
        position.version,
        position.event_no,
        position.event_seq,
        position.updated_at,
    )


def _row(row: sqlite3.Row) -> Org:
    return replace(
        Org.from_dict(
            # lucidlint: ignore record-shape the _row row wire; the keys are the table's columns
            {
                "id": row["org_id"],
                "name": row["name"],
                "address": row["address"] or "",
                "branch": row["branch"] or "",
                "note": row["note"] or "",
                "status": row["status"],
                "aliases": json.loads(row["aliases_json"] or "[]"),
            }
        ),
        version=row["version"],
    )


ORG = Kind(
    name="orgs",
    table="orgs",
    id_column="org_id",
    columns=(
        "org_id",
        "name",
        "address",
        "branch",
        "note",
        "status",
        "basis_json",
        "aliases_json",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    ),
    to_values=_values,
    from_row=_row,
    entity_kind="org",
    from_payload=Org.from_dict,
)
