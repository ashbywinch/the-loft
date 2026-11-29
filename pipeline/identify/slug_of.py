"""slug_of."""

from __future__ import annotations

import re


def slug_of(name: str) -> str:
    """An id fragment from a name — lowercase letters, digits and hyphens."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:40] or "new"
