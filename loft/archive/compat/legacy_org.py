"""legacy_org."""

from __future__ import annotations

from typing import Any

from loft.records.records import Org


# lucidlint: ignore record-shape the legacy legacy_org row wire; the old table's shape is the contract
def legacy_org(org: Org) -> dict[str, Any]:
    raw = org.to_dict()
    if raw.get("status") == "confirmed":
        raw.pop("status")
    return raw
