"""One entity a claim is about — its kind, its id and the name the family
meets. The archive's identity records are referenced by id (the id never
changes); the name travels beside it so a question can be asked without a
second read of the table.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, cast

from tools.records import is_valid_record_id

EntityKind = Literal["person", "place", "org", "item", "event"]

ENTITY_KINDS = frozenset({"person", "place", "org", "item", "event"})


@dataclass(frozen=True)
class EntityRef:
    """A typed pointer at one archive record, with its display name."""

    kind: EntityKind
    id: str
    name: str

    def __post_init__(self) -> None:
        if self.kind not in ENTITY_KINDS:
            raise ValueError(f"unknown entity kind: {self.kind!r}")
        if not is_valid_record_id(self.id):
            raise ValueError(f"invalid entity id: {self.id!r}")
        if not self.name.strip():
            raise ValueError("an entity reference needs its name")

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> EntityRef:
        """The reference a wire record states."""
        kind = str(raw.get("kind", ""))
        if kind not in ENTITY_KINDS:
            raise ValueError(f"unknown entity kind: {kind!r}")
        return cls(
            kind=cast(EntityKind, kind),
            id=str(raw.get("id", "")).strip(),
            name=str(raw.get("name", "")).strip(),
        )

    def to_dict(self) -> dict[str, Any]:
        """The reference as its wire record."""
        return {"kind": self.kind, "id": self.id, "name": self.name}
