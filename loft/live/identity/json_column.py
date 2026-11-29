"""One record field as its JSON column."""

from __future__ import annotations

import json
from typing import Any


def json_column(value: Any) -> str | None:
    """One record field as its JSON column — sorted and compact, non-ASCII
    kept: the one JSON-column wire the identity rows write, so two kinds can
    never format the same shape differently."""
    return None if value is None else json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
