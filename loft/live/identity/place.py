"""The places collection: one place's row mapping."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from typing import Any

from loft.live.identity.json_column import json_column
from loft.live.identity.kind import Kind
from loft.live.person_row import RowPosition
from tools.records import Place


def _values(place: Place, position: RowPosition) -> tuple[Any, ...]:
    return (
        place.id,
        place.name,
        place.note,
        place.precision,
        place.lat,
        place.lng,
        place.x,
        place.y,
        place.address,
        place.status,
        json_column(list(place.aliases)),
        json_column(place.basis),
        position.version,
        position.event_no,
        position.event_seq,
        position.updated_at,
    )


def _row(row: sqlite3.Row) -> Place:
    # lucidlint: ignore record-shape the _row row wire; the keys are the table's columns
    raw: dict[str, Any] = {
        "id": row["place_id"],
        "name": row["name"],
        "note": row["note"] or "",
        "precision": row["precision"] or "",
        "address": row["address"] or "",
        "status": row["status"],
        "aliases": json.loads(row["aliases_json"] or "[]"),
    }
    for key in ("lat", "lng", "x", "y"):
        if row[key] is not None:
            raw[key] = row[key]
    if row["basis_json"]:
        raw["basis"] = json.loads(row["basis_json"])
    return replace(Place.from_dict(raw), version=row["version"])


PLACE = Kind(
    name="places",
    table="places",
    id_column="place_id",
    columns=(
        "place_id",
        "name",
        "note",
        "precision",
        "lat",
        "lng",
        "x",
        "y",
        "address",
        "status",
        "aliases_json",
        "basis_json",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    ),
    to_values=_values,
    from_row=_row,
    entity_kind="place",
    from_payload=Place.from_dict,
)
