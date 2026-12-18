"""The identity records one refresh reads — the item documents' names and
the identity documents' own text."""

from __future__ import annotations

from dataclasses import dataclass

from loft.records.records import Org, Person, Place
from loft.records.search_documents import IdentityNames, identity_names
from loft.records.theme import Theme


@dataclass(frozen=True)
class SearchRecords:
    """The current identity records, keyed by their kind."""

    people: tuple[Person, ...]
    places: tuple[Place, ...]
    orgs: tuple[Org, ...]
    themes: tuple[Theme, ...]

    def names(self) -> IdentityNames:
        """The names an item's refs resolve against."""
        return identity_names(people=self.people, places=self.places, orgs=self.orgs, themes=self.themes)

    def person(self, entity_id: str) -> Person | None:
        return next((person for person in self.people if person.id == entity_id), None)

    def place(self, entity_id: str) -> Place | None:
        return next((place for place in self.places if place.id == entity_id), None)

    def org(self, entity_id: str) -> Org | None:
        return next((org for org in self.orgs if org.id == entity_id), None)

    def theme(self, entity_id: str) -> Theme | None:
        return next((theme for theme in self.themes if theme.id == entity_id), None)
