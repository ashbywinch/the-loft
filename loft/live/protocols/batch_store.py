"""BatchStore."""

from __future__ import annotations

from typing import Any, Protocol

from loft.live.protocols.identity_store import IdentityStore


class BatchStore(IdentityStore, Protocol):
    """What an adoption write needs beyond the identity surface (B6a): the
    batch and scan rows, and the page rows the adoption creates."""

    batches: Any
    pages: Any
