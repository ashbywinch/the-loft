"""legacy_relationship."""

from __future__ import annotations

from typing import Any

from loft.records.records import Relationship


# lucidlint: ignore record-shape the legacy legacy_relationship row wire; the old table's shape is the contract
def legacy_relationship(edge: Relationship) -> dict[str, Any]:
    raw = edge.to_dict()
    if raw.get("status") == "confirmed":
        raw.pop("status")
    return raw
