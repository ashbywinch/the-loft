"""One page's reading, per row number: the writing read for each row, the kind
the model gave that row, and — for an interjection — the point in the row it
goes into.

The read stage has two consumers of the same facts: the page's text (which the
review surface's drafts read) and the reading's line records (which carry the
kind and the point). Keeping them in one record means a row's text, its kind and
its point can never come from different readings.

The point is resolved here, once, against the row the interjection names: the
model quotes the words immediately before the point and `point_after` finds them
in that row's text. A quote that row does not contain (or contains twice) leaves
the offset unset — the target row is still known, the reviewer places the point
(VR21). The state is `proposed` when the offset resolved, never `confirmed`: the
reviewer's confirmation is the reviewer's, not the reader's.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.document.interjection_point import InterjectionPoint
from loft.document.row_transcript import RowTranscript
from loft.document.transcript import Transcript
from loft.document.transcript.point_after import point_after


@dataclass(frozen=True)
class RowRead:
    """One row as the reader read it: its writing, what it is, and where an
    interjection goes."""

    text: str
    kind: str = "body"
    interjection: InterjectionPoint | None = None


@dataclass(frozen=True)
class RowTexts:
    """A page's reading by row number: each row's read, and the helpers that
    read one row's facts."""

    rows: dict[int, RowRead]

    @classmethod
    def from_transcript(cls, transcript: Transcript) -> RowTexts:
        """The transcript as the page's reading, indexed by row number.

        A segment spanning several rows is one piece of writing: its text and
        its point belong to its FIRST row — the other rows it covers are blank
        (the page text joins the rows, so the sentence is not written twice) —
        while its kind belongs to every row it covers (the second row of an
        interjection is still interjection writing)."""
        covered = {number: one for one in transcript.row_transcripts for number in one.rows}
        texts = {number: (one.text if min(one.rows) == number else "") for number, one in covered.items()}
        return cls(
            rows={
                number: RowRead(
                    text=texts[number],
                    kind=one.kind,
                    interjection=_point(one, first=min(one.rows) == number, texts=texts),
                )
                for number, one in covered.items()
            }
        )

    @classmethod
    def from_report(cls, report: Any) -> RowTexts:
        """The reading a transcription report carries: the per-row text, kinds
        and points the read wrote down."""
        kinds = {int(number): str(kind) for number, kind in (report.row_kinds or {}).items()}
        points = {int(number): point for number, point in (report.interjections or {}).items()}
        return cls(
            rows={
                int(number): RowRead(
                    text=str(text),
                    kind=kinds.get(int(number), "body"),
                    interjection=points.get(int(number)),
                )
                for number, text in report.transcripts.items()
            }
        )

    def text(self, row: int) -> str:
        """What row `row` says ("" when the reading has nothing for it)."""
        return self.rows.get(row, RowRead(text="")).text

    def kind(self, row: int) -> str:
        """What row `row` is — body writing, an interjection, marginalia or a
        note."""
        return self.rows.get(row, RowRead(text="")).kind

    def interjection(self, row: int) -> InterjectionPoint | None:
        """Where row `row`'s interjection goes, or None when it is not one."""
        return self.rows.get(row, RowRead(text="")).interjection


def _point(one: RowTranscript, *, first: bool, texts: dict[int, str]) -> InterjectionPoint | None:
    """The point an interjection goes to: the target row it names, the offset
    of its quote in that row's text, and the state — proposed when the quote
    resolved, unset when it did not.

    A segment spanning several rows carries its point once, on its first row:
    one link per interjection row is the reading's contract."""
    if one.kind != "interjection" or not first or one.interjection_after is None:
        return None
    offset = point_after(texts.get(one.interjection_after, ""), one.interjection_after_text)
    return InterjectionPoint(
        target_row=one.interjection_after,
        char_offset=offset,
        state="proposed" if offset is not None else "unset",
    )
