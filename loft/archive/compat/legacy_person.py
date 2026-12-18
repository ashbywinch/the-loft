"""legacy_person."""

from __future__ import annotations

from typing import Any

from loft.archive.compat.legacy_record import legacy_record
from loft.records.records import Person


# lucidlint: ignore record-shape the legacy legacy_person row wire; the old table's shape is the contract
def legacy_person(person: Person) -> dict[str, Any]:
    """One person in the archive's own wire shape."""
    return legacy_record(person)
