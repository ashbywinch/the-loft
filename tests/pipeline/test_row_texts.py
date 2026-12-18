"""The page's reading, per row: text, kind, and the interjection's point.

The read stage's two consumers share this record, so the contract under test is
that one reading answers both of them: the text the page shows, and the kind and
point the reading's lines carry. A row read alone from a crop says what the
writing says, never what it is — the band's kind is the kind.
"""

from __future__ import annotations

import json

from loft.document.interjection_point import InterjectionPoint
from loft.document.transcript import Transcript
from loft.pipeline.transcribe.row_texts import RowTexts
from loft.pipeline.transcribe.transcription_report import TranscriptionReport


def _transcript(*segments: dict) -> Transcript:
    answer = json.dumps({"segments": list(segments)})
    return Transcript.from_answer(answer, rows=max(max(segment["rows"]) for segment in segments))


def test_a_row_carries_its_text_its_kind_and_no_point() -> None:
    reads = RowTexts.from_transcript(
        _transcript(
            {"rows": [1], "type": "body", "transcript": "Mallowfield Opera Centre"},
            {"rows": [2], "type": "marginalia", "transcript": "Send this first"},
        )
    )
    assert reads.text(1) == "Mallowfield Opera Centre"
    assert reads.kind(2) == "marginalia"
    assert reads.interjection(2) is None


def test_an_interjection_is_proposed_after_its_quoted_words() -> None:
    reads = RowTexts.from_transcript(
        _transcript(
            {"rows": [1], "type": "body", "transcript": "we played the Viols who Michael Tippett coached"},
            {
                "rows": [2],
                "type": "interjection",
                "transcript": "and sang",
                "interjection_after": 1,
                "interjection_after_text": "Viols who",
            },
        )
    )
    point = reads.interjection(2)
    assert point is not None
    assert point.target_row == 1
    assert point.state == "proposed"
    assert point.char_offset == len("we played the Viols who")


def test_a_point_that_cannot_be_resolved_is_unset_not_invented() -> None:
    """The target row stands when the quote does not match: the reviewer places
    the point, and the state says so (VR21)."""
    reads = RowTexts.from_transcript(
        _transcript(
            {"rows": [1], "type": "body", "transcript": "we played the Viols"},
            {"rows": [2], "type": "interjection", "transcript": "and sang", "interjection_after": 1},
        )
    )
    assert reads.interjection(2) == InterjectionPoint(target_row=1, char_offset=None, state="unset")


def test_a_segment_spanning_rows_owns_its_text_and_point_once() -> None:
    """A sentence broken across rows is one reading: its text and its point
    belong to its first row, while every row it covers is still that kind."""
    reads = RowTexts.from_transcript(
        _transcript(
            {"rows": [1], "type": "body", "transcript": "the music"},
            {
                "rows": [2, 3],
                "type": "interjection",
                "transcript": "was lovely",
                "interjection_after": 1,
                "interjection_after_text": "the music",
            },
        )
    )
    assert reads.text(2) == "was lovely"
    assert reads.text(3) == ""
    assert reads.kind(3) == "interjection"
    assert reads.interjection(2) is not None
    assert reads.interjection(3) is None


def test_a_report_hands_the_reading_back_with_its_kinds_and_points() -> None:
    """The read stage's seam is the report: the kinds and points it wrote down
    are what the reading's lines are given, so a report read back serves the
    same decision as the live run."""
    point = InterjectionPoint(target_row=1, char_offset=9, state="proposed")
    report = TranscriptionReport(
        page="p1.jpg",
        rows=2,
        transcripts={"1": "the music", "2": "sang"},
        row_kinds={"1": "body", "2": "interjection"},
        interjections={"2": point},
    )
    reads = RowTexts.from_report(report)
    assert reads.text(1) == "the music"
    assert reads.kind(2) == "interjection"
    assert reads.interjection(2) == point
    assert reads.interjection(1) is None
