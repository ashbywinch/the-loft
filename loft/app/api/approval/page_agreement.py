"""PageAgreement."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.file_store import DiskStore  # noqa: F401 — the architecture test's store-layer marker


@dataclass(frozen=True)
class PageAgreement:
    """The approved text of one page — the marker's content."""

    page: str
    text_sha: str
    text: str
    at: str
    by: str
