"""One reading line's wire: the reader's fields for a line of writing.

The read stage's draft lines and the reviewer's corrected rows publish the same
shape (index, text, box, orientation, box source, words), so the record owns it
once — `to_dict` is the words.json-shaped line both paths write.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ReadingLine:
    """One line of a page's reading, as the reading's line record."""

    index: int
    text: str
    box: list[float]
    orientation: int
    box_source: str
    words: list[dict[str, Any]]

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "text": self.text,
            "box": self.box,
            "orientation": self.orientation,
            "box_source": self.box_source,
            "words": self.words,
        }
