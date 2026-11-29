"""text_sha256."""

from __future__ import annotations

import hashlib


def text_sha256(text: str) -> str:
    """The sha256 of a text string — for fingerprinting in-memory inputs
    (the raw transcription a guess was built from)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
