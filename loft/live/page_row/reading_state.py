"""ReadingState."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ReadingState:
    """The page's full-reading blob and its row/word counts."""

    page_id: str
    reading_sha: str
    corrected_sha: str
    rows: int
    words: int
    event_seq: int = 0

    def to_dict(self) -> dict[str, Any]:
        # Two contracts meet here: the page event's reading blob names the shas
        # ``sha256``/``corrected`` (every stored reading and the app read those
        # keys), while the fields mirror the ``readings`` table's columns
        # ``reading_sha``/``corrected_sha``. Renaming either side is a schema
        # change, so the wire-to-column alias is the record's fixed mapping.
        # lucidlint: ignore record-shape the blob says sha256/corrected, the columns reading_sha/corrected_sha (#143)
        return {"sha256": self.reading_sha, "corrected": self.corrected_sha, "rows": self.rows, "words": self.words}
