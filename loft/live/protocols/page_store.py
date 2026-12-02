"""PageStore."""

from __future__ import annotations

from typing import Any, Protocol

from loft.live.protocols.item_store import ItemStore


class PageStore(ItemStore, Protocol):
    """What a page work write needs beyond the item surface (B4)."""

    pages: Any
    jobs: Any
