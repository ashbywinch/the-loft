"""The FTS5 search projection — a cache rebuilt from the typed rows.

The index lives in the live database (`search_docs` + `search`) and is a
projection: `refresh` applies the events since `sync_state('search')`, and
`rebuild` regenerates every document from the current rows. The write path
never touches it — `Change` commits the event and the typed rows only, so a
write never waits for a full-text update (TECHSPEC/05 §18.4).

Two objects: `SearchSource` reads the rows and builds the documents (the
expensive half, outside the writer's lock), and `SearchIndex` owns the cursor,
the index write and the query. Only the short delete-and-insert of the changed
documents is inside the transaction. A rebuild is recovery, not the happy
path, so it runs inside the rebuild's one transaction.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, ClassVar

from loft.live.search_hit import SearchHit
from loft.live.tables import (
    EventsTable,
    ItemRefsTable,
    ItemsTable,
    SearchDocsTable,
    SearchTable,
    SyncStateTable,
)
from tools.records import Item, Org, Person, Place
from tools.search_documents import (
    IdentityNames,
    SearchDocument,
    identity_names,
    item_document,
    org_document,
    person_document,
    place_document,
    query_terms,
    search_documents,
    theme_document,
)
from tools.theme import Theme

if TYPE_CHECKING:
    from loft.live.store import LiveStore

IDENTITY_KINDS = frozenset({"person", "place", "org", "theme"})


@dataclass(frozen=True)
class SearchRecords:
    """The identity records one refresh reads — the item documents' names and
    the identity documents' own text."""

    people: tuple[Person, ...]
    places: tuple[Place, ...]
    orgs: tuple[Org, ...]
    themes: tuple[Theme, ...]

    def names(self) -> IdentityNames:
        return identity_names(people=self.people, places=self.places, orgs=self.orgs, themes=self.themes)

    def person(self, entity_id: str) -> Person | None:
        return next((person for person in self.people if person.id == entity_id), None)

    def place(self, entity_id: str) -> Place | None:
        return next((place for place in self.places if place.id == entity_id), None)

    def org(self, entity_id: str) -> Org | None:
        return next((org for org in self.orgs if org.id == entity_id), None)

    def theme(self, entity_id: str) -> Theme | None:
        return next((theme for theme in self.themes if theme.id == entity_id), None)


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


class SearchIndex:
    """The search projection over one store: cursor, refresh, query, rebuild."""

    CURSOR: ClassVar[str] = "search"

    def __init__(self, store: LiveStore) -> None:
        self.store: LiveStore = store
        self.connection: sqlite3.Connection = store.connection
        self.docs: SearchDocsTable = SearchDocsTable(self.connection)
        self.index: SearchTable = SearchTable(self.connection)
        self.source: SearchSource = SearchSource(store)

    # -- the cursor ---------------------------------------------------------

    def cursor(self) -> int:
        """The last applied event seq; 0 when the index has never run."""
        row = SyncStateTable(self.connection).select(self.CURSOR)
        return 0 if row is None or row["seq"] is None else int(row["seq"])

    def _set_cursor(self, seq: int) -> None:
        SyncStateTable(self.connection).replace((self.CURSOR, seq, datetime.now(UTC).isoformat(), None))

    # -- reads --------------------------------------------------------------

    def __call__(self, text: str, *, limit: int = 50) -> tuple[SearchHit, ...]:
        """`store.search("house hunt")` — the facade's one read."""
        return self.query(text, limit=limit)

    def query(self, text: str, *, limit: int = 50) -> tuple[SearchHit, ...]:
        """The indexed hits for the words in *text*, best rank first.

        The query is words, never syntax: every term is quoted and the terms
        are ANDed, so a caller cannot write an FTS expression that fails to
        parse. A query with no words matches nothing."""
        terms = query_terms(text)
        if not terms:
            return ()
        match = " AND ".join(f'"{term}"' for term in terms)
        return tuple(
            SearchHit(
                entity_kind=str(row["entity_kind"]),
                entity_id=str(row["entity_id"]),
                title=str(row["title"]),
                rank=float(row["rank"]),
            )
            for row in self.index.query(match, limit=limit)
        )

    def documents(self) -> tuple[SearchDocument, ...]:
        """Every indexed document, in kind/id order — the index's own view."""
        return tuple(
            SearchDocument(
                kind=str(row["entity_kind"]),
                entity_id=str(row["entity_id"]),
                title=str(row["title"]),
                body=str(row["body"]),
            )
            for row in self.index.documents()
        )

    def digest(self) -> str:
        """A stable sha over the indexed documents, independent of doc_id."""
        digest = hashlib.sha256()
        for row in self.index.digest_rows():
            digest.update(json.dumps(asdict(row), sort_keys=True, ensure_ascii=False).encode("utf-8"))
        return digest.hexdigest()

    # -- the projector ------------------------------------------------------

    def refresh(self) -> int:
        """Apply the events since the cursor; return how many documents were
        written. A no-op costs one event-log read.

        The rows are read and the documents built *outside* the writer's lock;
        only the index write is inside it, so a concurrent change commits
        while the projector is still building."""
        cursor = self.cursor()
        events = EventsTable(self.connection).after(cursor)
        if not events:
            return 0
        target = int(events[-1]["seq"])
        dirty = self._dirty(events)
        documents = self.source.build(dirty)
        with self.store.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                self._write(documents, dirty, target)
                self.connection.execute("COMMIT")
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise
        return len(documents)

    def rebuild(self) -> int:
        """Regenerate every document from the current rows — the rebuild path.

        Runs inside the rebuild's transaction; it does not open one of its own."""
        documents = self.source.all_documents()
        self.docs.clear()
        self.index.clear()
        for document in documents:
            self._insert(document)
        self._set_cursor(EventsTable(self.connection).max_seq())
        return len(documents)

    def rebuild_now(self) -> int:
        """Rebuild the index in its own short transaction — the one-time
        migration and the operator's explicit resync."""
        with self.store.lock:
            self.connection.execute("BEGIN IMMEDIATE")
            try:
                count = self.rebuild()
                self.connection.execute("COMMIT")
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise
        return count

    # -- the dirty set and the write ---------------------------------------

    def _dirty(self, events: list[sqlite3.Row]) -> set[tuple[str, str]]:
        """The documents the events touched: the entity itself, and every item
        that names a changed person, place, org or theme."""
        dirty: set[tuple[str, str]] = set()
        refs = ItemRefsTable(self.connection)
        for event in events:
            kind = str(event["entity_kind"])
            entity_id = str(event["entity_id"])
            if kind == "item":
                dirty.add(("item", entity_id))
            elif kind in IDENTITY_KINDS:
                dirty.add((kind, entity_id))
                dirty.update(("item", item_id) for item_id in refs.for_ref(kind, entity_id))
        return dirty

    def _write(self, documents: list[SearchDocument], dirty: set[tuple[str, str]], target: int) -> None:
        """Replace the dirty documents and advance the cursor — one transaction."""
        for kind, entity_id in dirty:
            existing = self.docs.remove(kind, entity_id)
            if existing is not None:
                self.index.delete_doc(existing)
        for document in documents:
            self._insert(document)
        self._set_cursor(target)

    def _insert(self, document: SearchDocument) -> None:
        doc_id = self.docs.add(document.kind, document.entity_id)
        self.index.insert_doc(doc_id, document.title, document.body)


__all__ = ["SearchIndex", "SearchHit", "SearchSource", "SearchRecords"]
