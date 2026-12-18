"""A batch's page categories and the stage-gap questions over them.

The classification is one value: the pages and their records. The questions
that decide the classify/orient/read stages read only those two fields, so they
live here rather than on the batch view (which also owns paths and a store).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.records.page_classification import PageClassification


@dataclass(frozen=True)
class ClassifiedPages:
    """The pages and their category records."""

    pages: tuple[str, ...]
    classify: dict[str, Any]

    def text_pages(self) -> list[str]:
        """The pages whose category carries writing to read, in page order."""
        return PageClassification.text_pages(self.pages, self.classify)

    def row_pages(self) -> list[str]:
        """The text pages the row pipeline reads (they need an upright first)."""
        return [name for name in self.text_pages() if PageClassification.read_route(self.classify[name]) == "rows"]

    def classify_gap(self) -> str | None:
        """The classification's gap: a page with no record, or an unknown category."""
        unclassified = [name for name in self.pages if name not in self.classify]
        unknown = [
            name
            for name in self.pages
            if name in self.classify
            and PageClassification.category_of(self.classify[name]) not in PageClassification.CONTENT_KINDS
        ]
        if unclassified:
            return f"classify: {len(unclassified)} page(s) have no category, e.g. {unclassified[0]!r}"
        if unknown:
            return f"classify: {len(unknown)} page(s) carry an unknown category, e.g. {unknown[0]!r}"
        return None

    def stale(self) -> list[str]:
        """The pages whose classification is missing or unknown."""
        return [
            name
            for name in self.pages
            if name not in self.classify
            or PageClassification.category_of(self.classify[name]) not in PageClassification.CONTENT_KINDS
        ]
