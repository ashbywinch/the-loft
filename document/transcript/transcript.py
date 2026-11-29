"""Transcript."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import ClassVar

from document.row_transcript import RowTranscript
from document.transcript.transcript_error import TranscriptError


class Transcript:
    """The page's text, row by row, as the machine read it (the raw stage).

    The model sometimes wraps its JSON in a markdown fence; `Transcript._FENCE` is the
    mark `parse_segments` strips.

    `from_answer` is the whole contract: the model's answer and the number of
    rows that were numbered when it was asked. Every numbered row must appear
    in exactly one transcript — none missing, none twice — because a page read in
    part is a page that will be confirmed in part.
    """

    _FENCE: ClassVar[str] = "```"

    def __init__(self, row_transcripts: tuple[RowTranscript, ...]) -> None:
        self.row_transcripts: tuple[RowTranscript, ...] = row_transcripts

    @classmethod
    def parse_segments(cls, answer: str, *, rows: int) -> list[RowTranscript]:
        """The model's JSON answer (fence-tolerant) as the row transcripts of
        the page whose highest numbered row is ``rows``.

        The answer's own shape is checked here (it is JSON, and it carries a
        segments list); each segment is read against the contract by
        ``RowTranscript.from_dict``, so a caller gets transcripts it can trust
        or a refusal naming the segment and what is wrong with it."""
        stripped = answer.strip()
        if stripped.startswith(cls._FENCE):
            # strip the OUTER fence only: a valid JSON line starts with a brace,
            # a bracket or a quote, never a fence, so nothing inside is a fence
            lines = stripped.splitlines()
            if lines and lines[0].strip().startswith(cls._FENCE):
                lines = lines[1:]
            while lines and not lines[-1].strip():
                lines.pop()
            if lines and lines[-1].strip().startswith(cls._FENCE):
                lines = lines[:-1]
            stripped = "\n".join(lines).strip()
        try:
            parsed = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise TranscriptError(f"the answer is not JSON: {answer[:200]!r}") from exc
        if not isinstance(parsed, dict) or not isinstance(parsed.get("segments"), list):
            raise TranscriptError(f"the answer has no segments list: {answer[:200]!r}")
        try:
            return [
                RowTranscript.from_dict(segment, index=index, rows=rows)
                for index, segment in enumerate(parsed["segments"])
            ]
        except TranscriptError:
            raise
        except ValueError as exc:  # a segment the contract cannot read
            raise TranscriptError(str(exc)) from exc

    @classmethod
    def from_answer(cls, answer: str, rows: int | Sequence[int]) -> Transcript:
        """The model's answer for the rows that were numbered.

        `rows` is how many were numbered (1..N, a whole page) or the numbers
        themselves — a band carries a run of a page's rows, and its answer must
        cover exactly those."""
        wanted = tuple(range(1, rows + 1)) if isinstance(rows, int) else tuple(sorted(rows))
        highest = max(wanted, default=0)
        row_transcripts = cls.parse_segments(answer, rows=highest)
        claimed: dict[int, int] = {}  # row number -> the transcript that claimed it
        for index, row_transcript in enumerate(row_transcripts):
            for number in row_transcript.rows:
                if number in claimed:
                    raise TranscriptError(
                        f"row {number} is claimed twice: by transcript {claimed[number]} and transcript {index}"
                    )
                claimed[number] = index
        missing = sorted(set(wanted) - set(claimed))
        if missing:
            raise TranscriptError(f"the answer leaves {len(missing)} row(s) unread: {missing[:20]}")
        cls._refuse_repeats(row_transcripts)
        return cls(tuple(row_transcripts))

    @staticmethod
    def _refuse_repeats(row_transcripts: list[RowTranscript]) -> None:
        """One line of writing read twice is a duplicated transcript.

        Rows in a tight stack have bands that overlap, and a model shown them
        can return the same writing under two numbers — page-01's rows 13-16
        came back again as 17-20, word for word (a band overlap did it), and
        its tail stack repeated one line across 37, 39 and 41. Two rows may
        share a short word; a whole line twice means one row was read twice,
        so the answer is refused rather than half-believed."""
        long_enough = [one for one in row_transcripts if len(one.text.split()) >= 4]  # unread rows excluded
        seen: dict[str, int] = {}
        for index, one in enumerate(long_enough):
            key = " ".join(one.text.lower().split())
            if key in seen:
                raise TranscriptError(
                    f"transcripts {seen[key]} and {index} return the same line twice: {one.text[:60]!r}"
                )
            seen[key] = index

    def text_of(self, row: int) -> str:
        """What row `row` says — the transcripts that cover it, in order."""
        return " ".join(one.text for one in self.row_transcripts if row in one.rows)

    def kind_of(self, row: int) -> str:
        """What row `row` is: body writing, an injection, or marginalia."""
        for one in self.row_transcripts:
            if row in one.rows:
                return one.kind
        raise TranscriptError(f"row {row} was never read")
