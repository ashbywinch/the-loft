"""from_row."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from typing import Any

from loft.records.records import Person


# lucidlint: ignore record-shape the from_row row wire; the keys are the table's columns
def from_row(row: sqlite3.Row, residences: list[dict[str, Any]] | None = None) -> Person:
    def decoded(value: str | None) -> Any:
        return None if value is None else json.loads(value)

    # lucidlint: ignore record-shape the from_row row wire; the keys are the table's columns
    raw: dict[str, Any] = {
        "id": row["person_id"],
        "name": row["name"],
        "years": row["years"] or "—",
        "relation": row["relation"] or "",
        "bio": row["bio"] or "",
        "status": row["status"],
        "aliases": decoded(row["aliases_json"]) or [],
        "occupations": decoded(row["occupations_json"]) or [],
    }
    if residences:
        raw["residence"] = residences
    for key, column in (("email", "email"), ("pronouns", "pronouns"), ("hue", "hue")):
        value = row[column]
        if value is not None:
            raw[key] = value
    for key, column in (("dob", "dob_json"), ("dod", "dod_json"), ("basis", "basis_json")):
        value = decoded(row[column])
        if value is not None:
            raw[key] = value
    return replace(Person.from_dict(raw), version=row["version"])
