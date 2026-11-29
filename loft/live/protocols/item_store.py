"""ItemStore."""

from __future__ import annotations

from typing import Any, Protocol

from loft.live.protocols.identity_store import IdentityStore


class ItemStore(IdentityStore, Protocol):
    """What an item write needs beyond the identity surface (B2)."""

    items: Any
    content: Any
    reviews: Any

    # lucidlint: ignore record-shape the event row wire; the events table is the contract
    def events_for(self, entity_id: str, *, entity_kind: str = "person") -> list[dict]: ...
