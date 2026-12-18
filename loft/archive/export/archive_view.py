"""ArchiveView — the projection's read side over the live store (B7).

The projection engine (`loft/archive/projection.py`) builds the published JSON from a
narrow read surface; the file archive and this view both implement it, so the
parity command can derive the same files from each and diff them. Asset bytes
stay on the big disk (the database stores the catalog and shas), so those reads
delegate to the file archive; every record comes from the database.
"""

from __future__ import annotations

from loft.archive.archive import Archive
from loft.archive.compat_reviews import ImportsCompatibility
from loft.archive.export.identity_tables import orgs_table, people_table, places_table, themes_table
from loft.live.protocols import BatchStore
from loft.records.records import ImportsTable, Item, OrgsTable, PeopleTable, Person, Place, PlacesTable, ThemesTable


class ArchiveView:
    """The same reads the projection takes from the file archive, over the store."""

    def __init__(self, store: BatchStore, files: Archive) -> None:
        self.store: BatchStore = store
        self.files: Archive = files

    def item_ids(self) -> list[str]:
        return sorted(item.id for item in self.store.items.all())

    def get_item(self, item_id: str) -> Item | None:
        item = self.store.items.get(item_id)
        return None if item is None or item.status == "deleted" else item

    def read_content(self, item_id: str, filename: str) -> str | None:
        item = self.store.items.get(item_id)
        kind = next((asset.kind for asset in item.assets if asset.file == filename), None) if item is not None else None
        if kind not in Item.CONTENT_FILES:
            kind = filename.removesuffix(".txt")
        data = self.store.items.content(item_id, kind)
        return data.decode("utf-8") if data is not None else None

    def get_identity(self, name: str) -> PeopleTable | PlacesTable | OrgsTable | ThemesTable | ImportsTable | None:
        if name == "people":
            return people_table(self.store)
        if name == "places":
            return places_table(self.store)
        if name == "orgs":
            return orgs_table(self.store)
        if name == "themes":
            return themes_table(self.store)
        if name == "imports":
            return ImportsCompatibility(self.store, self.files).table()
        raise ValueError(f"unknown identity table: {name}")

    def proposed_people(self) -> list[Person]:
        return [person for person in self.store.people.all() if person.status == "proposed"]

    def proposed_places(self) -> list[Place]:
        return [place for place in self.store.places.all() if place.status == "proposed"]

    def read_file_bytes(self, item_id: str, filename: str) -> bytes | None:
        """Asset bytes are originals on the big disk; the database has the catalog."""
        return self.files.read_file_bytes(item_id, filename)
