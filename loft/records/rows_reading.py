"""The page's reading artefact: what the read stage measured and read.

The read stage persists one reading per page — the page's name and pixel size,
the rotation the reading is in, its revision, and the reader's lines with the
text read for each. That file (`<page>.rows.json` beside the guess) is this
class's wire: `from_dict` reads it and `to_dict` writes it, so the review's
rotate and the drafts seam read the same record the read stage wrote.

The lines are the reader's own line records (`loft/pipeline/detect/reader.py`); a
strip-era `layout.json` is a different artefact (`loft/pipeline/layout.py`'s Layout)
and a rotate reads either.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from loft.document.word import Word

# the reader's line records: index, text, box, orientation, box_source, words
LineRecords = list[dict[str, Any]]


@dataclass(frozen=True)
class Correction:
    """The reviewer's drawn row lines as the live store keeps them: the blob
    (the row-adjustments wire) and its content sha — the same sha a reading
    built from these lines carries in ``corrected``."""

    sha256: str
    blob: bytes


@dataclass
class RowsReading:
    """One page's reading: its page name, pixel size, rotation and lines.

    The rotate rewrites the record in place (the rotation, the dims and every
    line's box), so this one is mutable — the reading IS the state a rotate
    advances. ``corrected`` is the sha256 of the drawn row lines this reading
    was built from (empty for a draft reading): the read stage compares it with
    the correction on disk and re-reads only when they differ. The live store's
    content blob is the same record with the detector's ``words`` attached;
    the work ``rows.json`` leaves them in ``words.json``, so ``words`` is
    empty there and the wire omits the key."""

    # the line box source a one-call read (printed prose, a form) carries; the
    # row pipeline's lines carry the reader's or the corrected rows' source
    DIRECT_BOX_SOURCE = "direct"

    page: str
    width: int
    height: int
    rotation: int = 0
    revision: int = 1
    corrected: str = ""
    lines: LineRecords = field(default_factory=list)
    words: tuple[Word, ...] = ()

    def is_direct(self) -> bool:
        """Whether the page was read in one call (printed prose or a form).

        A reading has one provenance, so every line carries the same source: a
        direct read's is ``direct``, the row pipeline's is the reader's. A line
        with no source is a partial (or pre-provenance) reading, not a direct
        one — the stage re-reads it rather than trust an unknown read."""
        return bool(self.lines) and all(line.get("box_source") == self.DIRECT_BOX_SOURCE for line in self.lines)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> RowsReading:
        """The reading a rows.json or a live content blob holds."""
        return cls(
            page=str(raw["page"]),
            width=int(raw["width"]),
            height=int(raw["height"]),
            rotation=int(raw.get("rotation", 0)),
            revision=int(raw.get("revision", 1)),
            corrected=str(raw.get("corrected", "")),
            lines=list(raw.get("lines") or []),
            words=tuple(Word.from_dict(word) for word in raw.get("words") or []),
        )

    def for_page(self, page: str, *, rotation: int, revision: int) -> RowsReading:
        """The reading as the page event stores it: the target page, its
        applied orientation and revision."""
        return replace(self, page=page, rotation=rotation, revision=revision)

    def to_dict(self) -> dict[str, Any]:
        """The reading as its artefact: rows.json, or the live blob with words."""
        out: dict[str, Any] = {
            "page": self.page,
            "width": self.width,
            "height": self.height,
            "rotation": self.rotation,
            "revision": self.revision,
            "lines": list(self.lines),
        }
        if self.corrected:
            out["corrected"] = self.corrected
        if self.words:
            out["words"] = [word.to_dict() for word in self.words]
        return out
