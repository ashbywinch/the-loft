"""TableJson."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.archive.export.identity_export import IdentityExport


@dataclass(frozen=True)
class TableJson:
    """One identity table's publication: the table's key and its records."""

    key: str
    records: tuple[IdentityExport, ...]

    def to_dict(self) -> dict[str, list[dict[str, Any]]]:
        return {self.key: [record.to_dict() for record in self.records]}
