"""legacy_theme."""

from __future__ import annotations

from typing import Any

from loft.archive.compat.legacy_basis import legacy_basis
from loft.archive.compat.legacy_status import legacy_status
from loft.archive.compat.theme_status import theme_status
from loft.records.theme import Theme


# lucidlint: ignore record-shape the legacy legacy_theme row wire; the old table's shape is the contract
def legacy_theme(theme: Theme) -> dict[str, Any]:
    raw = dict(theme.to_dict())
    basis = raw.pop("basis", None)
    raw.pop("status", None)
    status = legacy_status(theme_status(theme), basis)
    if status != "confirmed":
        raw["status"] = status
    evidence = legacy_basis(basis)
    if evidence:
        raw["basis"] = evidence
    return raw
