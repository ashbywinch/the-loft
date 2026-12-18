"""Counts."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Counts:
    """The human archive's counts: the items and confirmed identity tables,
    plus the page and asset catalog the manifest carries."""

    items: int
    people: int
    places: int
    orgs: int
    themes: int
    relationships: int
    pages: int = 0
    assets: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "items": self.items,
            "people": self.people,
            "places": self.places,
            "orgs": self.orgs,
            "themes": self.themes,
            "relationships": self.relationships,
            "pages": self.pages,
            "assets": self.assets,
        }
