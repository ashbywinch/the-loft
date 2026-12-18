"""The page-fix answers: the rotate and the re-read.

The page the reviewer fixed and whether its transcription is now re-running in
the background — the surface greys the document while ``processing`` is true
and lets the reviewer navigate on.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PageProcessingAnswer:
    """A page-fix route's answer: the page and its re-read's state."""

    batch_id: str
    page: str
    processing: bool
    ok: bool = True
