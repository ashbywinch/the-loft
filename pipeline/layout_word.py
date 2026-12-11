"""One word of a layout line: the text and the box it was detected in.

The word's text is what the reviewer reads; its box is where the detector
found it (None when no detector boxed it). The word record rides in every
line's ``words``; the line's own fields are not per word.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class LayoutWord:
    """One word of a layout line — its text and its box."""

    word: str
    box: list[float] | None = None

    @classmethod
    def from_list(cls, words: Any) -> list[LayoutWord] | None:
        """The layout words a raw list states, or None when there is no list."""
        if not isinstance(words, list):
            return None
        return [cls.from_dict(word) for word in words if isinstance(word, dict)]

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> LayoutWord:
        """The word a layout line's ``words`` entry describes."""
        return cls(word=str(raw.get("word", "")), box=raw.get("box"))

    def to_dict(self) -> dict[str, Any]:
        """The word as its layout-JSON entry."""
        return {"word": self.word, "box": self.box}
