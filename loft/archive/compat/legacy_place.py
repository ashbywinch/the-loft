"""legacy_place."""

from __future__ import annotations

from typing import Any

from loft.archive.compat.legacy_record import legacy_record
from loft.records.records import Place


# lucidlint: ignore record-shape the legacy legacy_place row wire; the old table's shape is the contract
def legacy_place(place: Place) -> dict[str, Any]:
    return legacy_record(place)
