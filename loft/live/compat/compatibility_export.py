"""CompatibilityExport."""

from __future__ import annotations

from typing import Any

from loft.live.compat.legacy_org import legacy_org
from loft.live.compat.legacy_person import legacy_person
from loft.live.compat.legacy_place import legacy_place
from loft.live.compat.legacy_relationship import legacy_relationship
from loft.live.compat.legacy_theme import legacy_theme
from loft.live.compat.theme_status import theme_status
from loft.live.compat_proposed import ProposedCompatibility
from loft.live.protocols import IdentityStore
from tools.archive import Archive
from tools.records import OrgsTable, PeopleTable, PlacesTable, ThemesTable


class CompatibilityExport:
    """Rewrite the old-shape identity tables and proposed queue from the live store."""

    def __init__(self, store: IdentityStore, archive: Archive) -> None:
        self.store: IdentityStore = store
        self.archive: Archive = archive
        self.queue: ProposedCompatibility = ProposedCompatibility(store, archive)

    def write(self) -> tuple[str, ...]:
        """Write every table whose content moved and maintain the queue files;
        return the tables written. Every table is built before the first write,
        so a record the old reader cannot parse leaves the tree untouched."""
        # lucidlint: ignore record-shape the write row wire; the keys are the table's columns
        tables = {"people": self._people(), "places": self._places(), "orgs": self._orgs(), "themes": self._themes()}
        written = tuple(name for name, table in tables.items() if self._write(name, table))
        self.queue.write()
        return written

    def _people(self) -> PeopleTable:
        losers = self.store.aliases.losers("person")
        people = [
            legacy_person(person)
            for person in self.store.people.all()
            if person.status != "rejected" and person.id not in losers
        ]
        edges = [legacy_relationship(edge) for edge in self.store.relationships.all() if edge.status != "rejected"]
        # lucidlint: ignore record-shape the _people row wire; the keys are the table's columns
        return PeopleTable.from_dict({"people": people, "relationships": edges})

    def _places(self) -> PlacesTable:
        return PlacesTable.from_dict(
            {"places": [legacy_place(place) for place in self.store.places.all() if place.status != "rejected"]}
        )

    def _orgs(self) -> OrgsTable:
        return OrgsTable.from_dict(
            {"orgs": [legacy_org(org) for org in self.store.orgs.all() if org.status != "rejected"]}
        )

    def _themes(self) -> ThemesTable:
        return ThemesTable.from_dict(
            {"themes": [legacy_theme(theme) for theme in self.store.themes.all() if theme_status(theme) != "rejected"]}
        )

    def _write(self, name: str, table: Any) -> bool:
        current = self.archive.get_identity(name)
        if current is not None and current.to_dict() == table.to_dict():
            return False
        self.archive.save_identity(name, table)
        return True
