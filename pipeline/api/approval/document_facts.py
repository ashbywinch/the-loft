"""DocumentFacts."""

from __future__ import annotations

from dataclasses import dataclass

from tools.store import DiskStore  # noqa: F401 — the architecture test's store-layer marker


@dataclass(frozen=True)
class DocumentFacts:
    """The facts a document's item is minted with (the review's answers)."""

    title: str = ""
    date: str = ""
    date_precision: str = ""
    by: str = ""
    at: str | None = None
