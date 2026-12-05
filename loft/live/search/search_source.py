"""The row reads and document building — the projector's expensive half.

The source never touches the FTS tables: it reads the typed rows and builds
the documents, which the index writes after the source has finished. That is
what lets a write commit while the projector is still building.
"""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import TYPE_CHECKING

from loft.live.search.search_records import SearchRecords
from loft.live.tables import ItemsTable
from tools.records import Item
from tools.search_documents import (
    IdentityNames,
    SearchDocument,
    item_document,
    org_document,
    person_document,
    place_document,
    search_documents,
    theme_document,
)

if TYPE_CHECKING:
    from loft.live.store import LiveStore


class SearchSource:
    """The row reads and document building — the projector's expensive half."""

    def __init__(self, store: LiveStore) -> None:
        self.store: LiveStore = store

    @property
    def connection(self) -> sqlite3.Connection:
        return self.store.connection

    def records(self) -> SearchRecords:
        """The current identity records, rejected and merged-away records gone."""
        losers = self.store.aliases.losers("person")
        return SearchRecords(
            people=tuple(
                person for person in self.store.people.all() if person.status != "rejected" and person.id not in losers
            ),
            places=tuple(place for place in self.store.places.all() if place.status != "rejected"),
            orgs=tuple(org for org in self.store.orgs.all() if org.status != "rejected"),
            themes=tuple(self.store.themes.all()),
        )

    def item(self, entity_id: str) -> Item | None:
        """The item with its text embedded — the shape the publisher sees."""
        item = self.store.items.get(entity_id)
        if item is None or item.status == "deleted":
            return None
        raw = dict(item.raw)
        for kind in ("story", "transcription"):
            data = self.store.items.content(entity_id, kind)
            if data is not None:
                raw[kind] = data.decode("utf-8")
        return replace(item, raw=raw)

    def items(self) -> list[Item]:
        """Every current item, in the store's order."""
        return [item for item_id in ItemsTable(self.connection).ids() if (item := self.item(item_id)) is not None]

    def build(self, dirty: set[tuple[str, str]]) -> list[SearchDocument]:
        """Build the documents for the dirty entities."""
        records = self.records()
        names = records.names()
        documents: list[SearchDocument] = []
        for kind, entity_id in sorted(dirty):
            document = self._document(kind, entity_id, records=records, names=names)
            if document is not None:
                documents.append(document)
        return documents

    def all_documents(self) -> tuple[SearchDocument, ...]:
        """Every current document — the rebuild's list, through the same
        builder the published projection uses."""
        records = self.records()
        return search_documents(
            items=self.items(),
            people=records.people,
            places=records.places,
            orgs=records.orgs,
            themes=records.themes,
        )

    def _document(
        self,
        kind: str,
        entity_id: str,
        *,
        records: SearchRecords,
        names: IdentityNames,
    ) -> SearchDocument | None:
        """One entity's document, or None when it is gone or unpublished."""
        if kind == "item":
            item = self.item(entity_id)
            return None if item is None else item_document(item, names=names)
        if kind == "person":
            person = records.person(entity_id)
            return None if person is None else person_document(person)
        if kind == "place":
            place = records.place(entity_id)
            return None if place is None else place_document(place)
        if kind == "org":
            org = records.org(entity_id)
            return None if org is None else org_document(org)
        if kind == "theme":
            theme = records.theme(entity_id)
            return None if theme is None else theme_document(theme)
        return None
