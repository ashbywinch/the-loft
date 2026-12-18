"""The projection's index: the items a reader browses, and the day they were made.

The index is the projection's entry point (index.json): every live item,
sorted by date then id so the same archive always publishes the same index,
with the generation date of the publish. Its wire form (``{"generated": …,
"items": [...]}``) is this class's dict.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

from loft.archive.projection_dates import attach_date_fields
from loft.document.date_text import date_text
from loft.document.date_value import DateValue

if TYPE_CHECKING:
    from loft.records.records import Item


@dataclass(frozen=True)
class ProjectionIndex:
    """The published index — the day it was generated, the items it lists."""

    generated: str
    items: tuple[Item, ...]

    @classmethod
    def build(cls, items: list[Item], *, today: date | None = None) -> ProjectionIndex:
        """The index of *items* for *today* (the given day, or the wall
        clock): sorted by date then id — deterministic, so the same archive
        always publishes the same projection."""
        return cls(
            generated=(today or date.today()).isoformat(),
            items=tuple(sorted(items, key=lambda item: (item.date, item.id))),
        )

    def to_dict(self) -> dict[str, Any]:
        """The index as its wire record — index.json.

        The transcriptions are NOT in the index: they are one copy in
        `transcripts.json`, fetched by the Item/Search routes. The card gets
        a boolean so the home can count documents awaiting identification
        without the text.
        """
        items: list[dict[str, Any]] = []
        for item in self.items:
            wire = item.to_dict()
            text = wire.pop("transcription", None)
            wire["has_transcription"] = bool(text)
            value = (
                DateValue.from_dict(dict(item.raw["date_json"]))
                if item.raw.get("date_json")
                else (
                    DateValue.from_legacy(item.date, item.date_precision, item.raw.get("date2")) if item.date else None
                )
            )
            if value is not None:
                wire["date_json"] = value.to_dict()
                wire["date_text"] = date_text(value)
            for kind in ("people", "places", "orgs", "themes", "items"):
                for ref in wire.get(kind) or []:
                    if isinstance(ref, dict):
                        attach_date_fields(ref, "date")
            items.append(wire)
        return {"generated": self.generated, "items": items}
