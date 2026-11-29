"""TranscriptError."""

from __future__ import annotations


class TranscriptError(ValueError):
    """The model's answer violates the contract — fail loudly, never merge."""
