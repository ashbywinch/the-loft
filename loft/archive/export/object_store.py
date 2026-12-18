"""The object-store boundary the read-model publisher writes through."""

from __future__ import annotations

from typing import Protocol


class ObjectStore(Protocol):
    """The small object store surface the publisher needs (R2 in production)."""

    def put(self, key: str, body: bytes, *, content_type: str) -> None: ...

    def get(self, key: str) -> bytes | None: ...

    def delete(self, key: str) -> None: ...

    def list(self, prefix: str) -> tuple[str, ...]: ...
