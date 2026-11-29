"""IdentityStore."""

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
