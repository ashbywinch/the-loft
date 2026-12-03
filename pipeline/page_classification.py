"""One page's content classification: the category the classifier chose.

The category is the whole answer, because it is the routing decision: a
photograph, a drawing or a postcard's picture side carries nothing to read; a
printed page takes one direct transcription; handwriting takes the row
pipeline; a form is read as structure. The class owns the category vocabulary
and that one rule, because they are rules about a classification, not about
the model that produced one, and `classify.json`'s per-page record is this
class's dict.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PageClassification:
    """The category a page was given."""

    CONTENT_KINDS = ("photograph", "printed", "handwriting", "postcard_face", "form", "drawing")
    # the categories that carry writing to read; the rest carry none
    TEXT_KINDS = ("printed", "handwriting", "form")
    # what the categories were called before 2026-11-02 — a record is never rewritten
    LEGACY_KINDS = {"text": "handwriting", "photo": "photograph"}
    READ_ROUTES = ("none", "direct", "rows", "structured")

    kind: str

    @staticmethod
    # lucidlint: ignore record-shape the classification wire; PageClassification is the record
    def text_pages(pages: Collection[str], classify: dict[str, Any]) -> list[str]:
        """The pages whose category carries writing to read, in the caller's order."""
        return [
            name
            for name in pages
            if name in classify and PageClassification.category_of(classify[name]) in PageClassification.TEXT_KINDS
        ]

    @staticmethod
    # lucidlint: ignore record-shape the classification wire; PageClassification is the record
    def category_of(entry: dict[str, Any]) -> str:
        """A classify record's category, old spellings included."""
        kind = str(entry.get("kind", "")).strip().lower()
        return PageClassification.LEGACY_KINDS.get(kind, kind)

    @staticmethod
    # lucidlint: ignore record-shape the classification wire; PageClassification is the record
    def read_route(entry: dict[str, Any]) -> str:
        """How a page is read, by its category — the one routing rule."""
        kind = PageClassification.category_of(entry)
        if kind == "printed":
            return "direct"
        if kind == "handwriting":
            return "rows"
        if kind == "form":
            return "structured"
        return "none"

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PageClassification:
        """The classification a ``classify.json`` record states. A record written
        under an older shape may carry fields the record no longer has; they are
        ignored, never a reason to refuse the page."""
        return cls(str(raw["kind"]))

    def to_dict(self) -> dict[str, Any]:
        """The classification as its ``classify.json`` record."""
        return {"kind": self.kind}
