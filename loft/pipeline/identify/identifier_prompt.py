"""The identification prompt, loaded from the shared Worker JSON file.

Both the Python pipeline and the Worker's TypeScript port read the same
file, so the prompt text has one home and the two implementations cannot
drift apart.
"""

from __future__ import annotations

from pathlib import Path

from loft.pipeline.prompt_text import IdentifierPrompts

__all__ = ["IdentifierPrompt", "IdentifierPrompts"]


class IdentifierPrompt:
    """The identifier's system prompt, read once from the shared JSON."""

    @classmethod
    def load(cls, path: Path | None = None) -> str:
        """The prompt text, failing loudly on a missing or malformed file."""
        return IdentifierPrompts.load(path).system
