"""ItemJson."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.archive.export.asset_json import AssetJson
from loft.archive.export.content_entry import ContentEntry
from loft.archive.export.ref_json import RefJson
from loft.archive.export.viewer_extra import ViewerExtra
from loft.document.date_value import DateValue


@dataclass(frozen=True)
class ItemJson:
    """One item's publication: the dated document's identity, its references,
    its assets and the confirmed or pending content."""

    schema: int
    id: str
    type: str
    title: str
    date: DateValue | None
    date_text: str
    description: str
    source: str
    provenance: str
    sensitive: bool
    people: tuple[RefJson, ...]
    places: tuple[RefJson, ...]
    orgs: tuple[RefJson, ...]
    themes: tuple[RefJson, ...]
    items: tuple[RefJson, ...]
    assets: tuple[AssetJson, ...]
    content: tuple[ContentEntry, ...]
    viewer_extra: tuple[ViewerExtra, ...]

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "schema": self.schema,
            "id": self.id,
            "type": self.type,
            "title": self.title,
            "date": self.date.to_dict() if self.date is not None else None,
            "date_text": self.date_text,
            "description": self.description,
            "source": self.source,
            "provenance": self.provenance,
            "sensitive": self.sensitive,
            "people": [ref.to_dict() for ref in self.people],
            "places": [ref.to_dict() for ref in self.places],
            "orgs": [ref.to_dict() for ref in self.orgs],
            "themes": [ref.to_dict() for ref in self.themes],
            "items": [ref.to_dict() for ref in self.items],
            "assets": [asset.to_dict() for asset in self.assets],
        }
        for entry in self.content:
            data[entry.kind] = entry.value
        for extra in self.viewer_extra:
            data[extra.key] = extra.value
        return data
