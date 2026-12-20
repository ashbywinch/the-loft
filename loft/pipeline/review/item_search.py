"""The review's items as a searchable index, delegated to the shared TS engine."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from loft.pipeline.shared_engine import EngineBridgeError, SharedEngine


@dataclass(frozen=True)
class SearchInput:
    """The search request: the items, query and rank limit."""

    items: list[Mapping[str, Any]]
    query: str
    limit: int


class ItemSearch:
    """The review's item search, backed by the shared engine's one index."""

    def __init__(self, items: Iterable[Mapping[str, Any]]) -> None:
        self._items: list[Mapping[str, Any]] = list(items)

    @classmethod
    def of(cls, items: Iterable[Mapping[str, Any]]) -> ItemSearch:
        """The index over the items the review holds."""
        return cls(items)

    def search(self, query: str, *, limit: int = 5) -> tuple[str, ...]:
        """The item ids that contain EVERY word of the query, best first."""
        try:
            result = SharedEngine.run("search_review_items", SearchInput(items=self._items, query=query, limit=limit))
        except EngineBridgeError as error:
            raise RuntimeError(error.message) from error
        if not isinstance(result, list):
            raise RuntimeError("the shared engine returned no search results")
        return tuple(str(item) for item in result)
