"""to_row."""

from __future__ import annotations

import json
from typing import Any

from loft.live.person_row.row_position import RowPosition
from loft.records.records import Person


def to_row(person: Person, position: RowPosition) -> tuple[Any, ...]:
    """The column values for one person row, in `people`'s column order."""
    return (
        person.id,
        person.name,
        person.years,
        person.relation,
        person.bio,
        person.email,
        person.pronouns,
        person.hue,
        person.status,
        _json(person.dob.to_dict() if person.dob is not None else None),
        _json(person.dod.to_dict() if person.dod is not None else None),
        _json(list(person.aliases)),
        _json(list(person.occupations)),
        _json(person.basis),
        position.version,
        position.event_no,
        position.event_seq,
        position.updated_at,
    )


def _json(value: Any) -> str | None:
    """The JSON column text for a value, or None when it has no value."""
    return None if value is None else json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
