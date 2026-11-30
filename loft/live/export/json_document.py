"""JsonDocument."""

from __future__ import annotations

from typing import Any, Protocol


class JsonDocument(Protocol):
    """A published JSON document: the record that owns its wire."""

    def to_dict(self) -> Any: ...
