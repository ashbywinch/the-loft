"""legacy_record."""

from __future__ import annotations

from typing import Any

from loft.archive.compat.legacy_basis import legacy_basis
from loft.archive.compat.legacy_status import legacy_status


# lucidlint: ignore record-shape the legacy legacy_record row wire; the old table's shape is the contract
def legacy_record(record: Any) -> dict[str, Any]:
    raw = record.to_dict()
    raw.pop("status", None)
    raw.pop("basis", None)
    status = legacy_status(record.status, record.basis)
    if status != "confirmed":
        raw["status"] = status
    basis = legacy_basis(record.basis)
    if basis:
        raw["basis"] = basis
    return raw
