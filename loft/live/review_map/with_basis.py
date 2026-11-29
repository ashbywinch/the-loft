"""with_basis."""

from __future__ import annotations

from typing import Any


# lucidlint: ignore record-shape the decision basis wire the migration writes
def with_basis(assigned: dict[str, str], basis: dict[str, Any] | None) -> dict[str, Any]:
    """The assigned basis/confidence plus the reviewer's own words beside it."""
    out: dict[str, Any] = dict(assigned)
    for key, value in (basis or {}).items():
        out.setdefault(key, value)
    return out
