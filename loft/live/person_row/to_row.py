"""to_row."""

from __future__ import annotations

from typing import Any

from loft.live.person_row.json_value import json_value
from loft.live.person_row.row_position import RowPosition
from tools.records import Person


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
        json_value(person.dob.to_dict() if person.dob is not None else None),
        json_value(person.dod.to_dict() if person.dod is not None else None),
        json_value(list(person.aliases)),
        json_value(list(person.occupations)),
        json_value(person.basis),
        position.version,
        position.event_no,
        position.event_seq,
        position.updated_at,
    )
