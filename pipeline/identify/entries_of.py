"""entries_of."""

from __future__ import annotations

from typing import Any


# lucidlint: ignore record-shape the model's parsed JSON entries
def entries_of(parsed: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """One list of the model's answer, each entry carrying its kind — the
    list's key is what makes an entry a person or a place."""
    raw = parsed.get(key)
    if not isinstance(raw, list):
        return []
    kind = "person" if key == "people" else "place"
    return [{"kind": kind, **entry} for entry in raw if isinstance(entry, dict)]
