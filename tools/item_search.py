"""The review's items as a searchable index: every query word must appear.

`search_items` answers one question: which recorded items mention these words?
A substring test cannot answer it — "walter 1917" is not a phrase in any
document — and a model asked to search writes exactly that kind of query. The
index is built once from the items in hand and searched by words; quotes and
the words and/or/not/near are punctuation, not syntax.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, ClassVar


class ItemSearch:
    """The archive's items as a word index: build it, then search its terms.

    Items rank by how often they mention the query words, then by length: a
    long document that discusses the topic outranks a short title that only
    names it.
    """

    TERM: ClassVar[re.Pattern[str]] = re.compile(r"[^\W_]+(?:'[^\W_]+)*", re.UNICODE)
    OPERATORS: ClassVar[frozenset[str]] = frozenset({"and", "or", "not", "near"})

    def __init__(self, items: Iterable[Mapping[str, Any]]) -> None:
        self._postings: dict[str, dict[str, int]] = {}
        self._lengths: dict[str, int] = {}
        self._order: dict[str, int] = {}
        for index, item in enumerate(items):
            item_id = str(item["id"])
            text = " ".join(str(item.get(key) or "") for key in ("title", "story", "transcription"))
            tokens = self.TERM.findall(self._fold(text))
            self._lengths[item_id] = max(len(tokens), 1)
            self._order[item_id] = index
            for term in tokens:
                postings = self._postings.setdefault(term, {})
                postings[item_id] = postings.get(item_id, 0) + 1

    @staticmethod
    def _fold(value: str) -> str:
        """Lowercase and strip diacritics, so a name typed without accents matches."""
        decomposed = unicodedata.normalize("NFKD", value.casefold())
        return "".join(char for char in decomposed if not unicodedata.combining(char))

    @classmethod
    def of(cls, items: Iterable[Mapping[str, Any]]) -> ItemSearch:
        """The index over the items the review holds."""
        return cls(items)

    @classmethod
    def terms(cls, query: str) -> tuple[str, ...]:
        """The words a query is searched by — the index's own tokenisation."""
        return tuple(dict.fromkeys(term for term in cls.TERM.findall(cls._fold(query)) if term not in cls.OPERATORS))

    def search(self, query: str, *, limit: int = 5) -> tuple[str, ...]:
        """The item ids that contain EVERY word of the query, best first."""
        return self.search_terms(self.terms(query), limit=limit)

    def search_terms(self, terms: Sequence[str], *, limit: int = 5) -> tuple[str, ...]:
        """The item ids that contain every given term, best first."""
        if not terms:
            return ()
        postings: list[dict[str, int]] = []
        for term in terms:
            found = self._postings.get(term)
            if not found:
                return ()
            postings.append(found)
        candidates = set(postings[0])
        for found in postings[1:]:
            candidates &= set(found)
        if not candidates:
            return ()

        ranked = sorted(
            candidates,
            key=lambda item_id: (
                -sum(found[item_id] for found in postings),
                -self._lengths[item_id],
                self._order[item_id],
            ),
        )
        return tuple(ranked[:limit])
