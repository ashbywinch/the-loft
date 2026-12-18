"""IdentityExport."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from loft.records.records import Org, Person, Place, Relationship
from loft.records.theme import Theme

IdentityRecord = Person | Place | Org | Theme | Relationship


@dataclass(frozen=True)
class IdentityExport:
    """One identity table's published record: the domain record's own wire,
    its confirmation, the email the publication omits and the estimated flag
    the display reads."""

    record: IdentityRecord
    omit: tuple[str, ...] = ()
    estimated: bool | None = field(default=None)

    def to_dict(self) -> dict[str, Any]:
        data = self.record.to_dict()
        for key in self.omit:
            data.pop(key, None)
        data["status"] = "confirmed"
        estimated = self.estimated if self.estimated is not None else self._estimated()
        if estimated:
            data["estimated"] = True
        return data

    def _estimated(self) -> bool:
        basis = getattr(self.record, "basis", None)
        if isinstance(self.record, Relationship):
            return self.record.status == "estimated"
        if not basis:
            return False
        return basis.get("basis") in ("recollection", "inference") and basis.get("confidence") != "certain"
