"""Approval."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.file_store import DiskStore  # noqa: F401 — the architecture test's store-layer marker


@dataclass(frozen=True)
class Approval:
    """What approving one page did: its agreement and the document's state."""

    page: str
    item_id: str
    document_complete: bool
    pages_approved: int
    pages_total: int
