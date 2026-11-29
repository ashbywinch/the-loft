"""page_id_of."""

from __future__ import annotations


def page_id_of(batch_id: str, page: str) -> str:
    """The page's stable id — the batch and the page file name, never the bare
    file name (two batches both have a page-01)."""
    return f"{batch_id}/{page}"
