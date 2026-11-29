"""event_hash."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from typing import Any

from loft.live.event.canonical_event import canonical_event


def event_hash(record: Mapping[str, Any]) -> str:
    """The event's sha256 over the frozen columns."""
    return hashlib.sha256(canonical_event(record).encode("utf-8")).hexdigest()
