"""The store surface the identity service and its exporter need.

`LiveStore` implements it — over a file database or an in-memory one — so the
service is typed against the contract rather than a concrete store
(TECHSPEC/08 §19.7). The members are `Any` on purpose: each repository's
concrete type is the one the store exposes, and the contract suite pins the
behaviour in both database modes.
"""

from __future__ import annotations

from typing import Any, Protocol


class IdentityStore(Protocol):
    """What an identity write needs from a live store."""

    lock: Any
    people: Any
    places: Any
    orgs: Any
    themes: Any
    relationships: Any
    aliases: Any
    identities: Any

    def change(self, *, actor: str, note: str = "", command_id: str | None = None) -> Any: ...


class ItemStore(IdentityStore, Protocol):
    """What an item write needs beyond the identity surface (B2)."""

    items: Any
    content: Any
    reviews: Any

    # lucidlint: ignore record-shape the event row wire; the events table is the contract
    def events_for(self, entity_id: str, *, entity_kind: str = "person") -> list[dict]: ...


class PageStore(ItemStore, Protocol):
    """What a page work write needs beyond the item surface (B4)."""

    pages: Any
