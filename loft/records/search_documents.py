"""The search index's documents — one record per thing a reader can find.

The live database's FTS5 index and the published `search.json` are the same
documents: the published index is the client's copy of what the FTS table
holds. Building them in one place is what keeps the two from drifting.

Only published items are documents. An item's body is the text its card and
reader expose — the description, the story, the transcription and the names
of the people, places, orgs and themes it links — so a search for a name
finds the letters that mention it, exactly as the app always did.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from loft.records.fold import fold
from loft.records.records import Item, Org, Person, Place
from loft.records.theme import Theme

TERM: re.Pattern[str] = re.compile(r"[^\W_]+(?:'[^\W_]+)*", re.UNICODE)
OPERATORS: frozenset[str] = frozenset({"and", "or", "not", "near"})


def query_terms(query: str) -> tuple[str, ...]:
    """The words a query searches for — the review search's tokenizer, so the
    FTS index and today's `search_items` read a query the same way."""
    return tuple(dict.fromkeys(term for term in TERM.findall(fold(query)) if term not in OPERATORS))


@dataclass(frozen=True)
class SearchDocument:
    """One searchable record: its entity, its title and the searchable body."""

    kind: str
    entity_id: str
    title: str
    body: str

    @property
    def text(self) -> str:
        """Everything the index searches — the title then the body."""
        return " ".join(part for part in (self.title, self.body) if part)

    def wire(self) -> SearchDocumentWire:
        """The published wire record: the client searches `text` and links `id`."""
        return SearchDocumentWire(id=self.entity_id, kind=self.kind, title=self.title, text=self.text)


@dataclass(frozen=True)
class SearchDocumentWire:
    """One published document: the fields the client reads."""

    id: str
    kind: str
    title: str
    text: str


@dataclass(frozen=True)
class SearchIndexWire:
    """The published index file — its documents; no run-time stamp, so an
    unchanged archive publishes an identical file."""

    documents: list[SearchDocumentWire]


@dataclass(frozen=True)
class IdentityNames:
    """The linked identity records' display names, by kind — what an item's
    document body names beside its own text."""

    people: Mapping[str, str]
    places: Mapping[str, str]
    orgs: Mapping[str, str]
    themes: Mapping[str, str]


def published(item: Item) -> bool:
    """Whether a reader meets the item on a discovery surface — the app's
    `published()` rule: a draft is private, and a clarification fragment, a
    reflection and an evidence record render only on the pages they attest."""
    if item.status == "draft":
        return False
    flags = ("clarification", "reflection", "evidence")
    return not any(bool(item.raw.get(flag)) for flag in flags)


def item_document(item: Item, *, names: IdentityNames) -> SearchDocument | None:
    """One published item's document, or None when it is not searchable."""
    if not published(item):
        return None
    parts = [
        item.description,
        str(item.raw.get("story") or ""),
        str(item.raw.get("transcription") or ""),
    ]
    for refs, display in (
        (item.people_refs, names.people),
        (item.place_refs, names.places),
        (item.org_refs, names.orgs),
        (item.theme_refs, names.themes),
    ):
        parts.extend(display[ref.id] for ref in refs if ref.id in display)
    return SearchDocument(
        kind="item",
        entity_id=item.id,
        title=item.title,
        body=" ".join(part for part in parts if part),
    )


def person_document(person: Person) -> SearchDocument:
    """A person's document: the name, the aliases and the bio."""
    body = " ".join(part for part in (*person.aliases, person.relation, person.bio) if part)
    return SearchDocument(kind="person", entity_id=person.id, title=person.name, body=body)


def place_document(place: Place) -> SearchDocument:
    """A place's document: the name, its aliases, note and address."""
    aliases = place.aliases or ()
    body = " ".join(part for part in (*aliases, place.note, place.address) if part)
    return SearchDocument(kind="place", entity_id=place.id, title=place.name, body=body)


def org_document(org: Org) -> SearchDocument:
    """An organisation's document: the name, its note, address and branch."""
    body = " ".join(part for part in (org.note, org.address, org.branch) if part)
    return SearchDocument(kind="org", entity_id=org.id, title=org.name, body=body)


def theme_document(theme: Theme) -> SearchDocument:
    """A theme's document: the title and the curator's subtitle."""
    subtitle = str(theme.raw.get("subtitle") or "")
    return SearchDocument(kind="theme", entity_id=theme.id, title=theme.title, body=subtitle)


def _names(records: Iterable[Any], attribute: str) -> dict[str, str]:
    return {str(record.id): str(getattr(record, attribute)) for record in records}


def identity_names(
    *,
    people: Iterable[Person],
    places: Iterable[Place],
    orgs: Iterable[Org],
    themes: Iterable[Theme],
) -> IdentityNames:
    """The names an item document resolves its refs against."""
    return IdentityNames(
        people=_names(people, "name"),
        places=_names(places, "name"),
        orgs=_names(orgs, "name"),
        themes=_names(themes, "title"),
    )


def search_documents(
    *,
    items: Iterable[Item],
    people: Iterable[Person],
    places: Iterable[Place],
    orgs: Iterable[Org],
    themes: Iterable[Theme],
) -> tuple[SearchDocument, ...]:
    """Every document the index holds: the published items, then the identity
    records and themes a reader can look up."""
    people = tuple(person for person in people if person.status != "rejected")
    places = tuple(place for place in places if place.status != "rejected")
    orgs = tuple(org for org in orgs if org.status != "rejected")
    themes = tuple(themes)
    names = identity_names(people=people, places=places, orgs=orgs, themes=themes)
    documents: list[SearchDocument] = []
    for item in items:
        document = item_document(item, names=names)
        if document is not None:
            documents.append(document)
    documents.extend(person_document(person) for person in people)
    documents.extend(place_document(place) for place in places)
    documents.extend(org_document(org) for org in orgs)
    documents.extend(theme_document(theme) for theme in themes)
    return tuple(documents)
