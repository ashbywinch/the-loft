"""One search hit — the entity the index matched and its rank."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SearchHit:
    """A match: the entity kind and id, the title, and the FTS rank (lower is
    better). The caller resolves the entity through its own read surface."""

    entity_kind: str
    entity_id: str
    title: str
    rank: float
