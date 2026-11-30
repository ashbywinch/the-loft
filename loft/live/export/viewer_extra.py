"""ViewerExtra."""

from __future__ import annotations

from typing import Any, NamedTuple


class ViewerExtra(NamedTuple):
    """One viewer-only field the record carries through to the publication."""

    key: str
    value: Any
