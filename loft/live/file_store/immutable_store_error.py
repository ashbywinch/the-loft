"""ImmutableStoreError."""

from __future__ import annotations

from loft.live.file_store.store_error import StoreError


class ImmutableStoreError(StoreError):
    """Raised when a write targets an existing file — the append-only rule."""
