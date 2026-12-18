"""One reading line's wire: the reader's fields for a line of writing.

The read stage's draft lines and the reviewer's corrected rows publish the same
shape (index, text, box, orientation, box source, words), so the record owns it
once — `to_dict` is the words.json-shaped line both paths write.

The read also rules what each line IS and, for an interjection, where it goes:
`kind` is one of `body`, `interjection`, `marginalia` or `note`, and
`interjection` is the point `{target_row, char_offset, state}` or absent on
writing that goes nowhere. The line carries them so a work-tree rollback serves
the same decision as the live store — the read is the record, not the database.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.document.interjection_point import InterjectionPoint


@dataclass(frozen=True)
class ReadingLine:
    """One line of a page's reading, as the reading's line record."""

    index: int
    text: str
    box: list[float]
    orientation: int
    box_source: str
    words: list[dict[str, Any]]
    kind: str = "body"
    interjection: InterjectionPoint | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "index": self.index,
            "text": self.text,
            "box": self.box,
            "orientation": self.orientation,
            "box_source": self.box_source,
            "words": self.words,
            "kind": self.kind,
        }
        if self.interjection is not None:
            out["interjection"] = self.interjection.to_dict()
        return out
