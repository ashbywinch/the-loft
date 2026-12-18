"""The page's transcript: what each of its rows says.

A page is read by showing the model the page with its rows numbered — one
number per row — and asking for the writing of each numbered row. The answer
is a list of segments; each names the rows it covers, says what it is (body
writing, an interjection, marginalia or a note), gives its transcript, and — for
an interjection — the row and the words it goes after. That segment is
`RowTranscript` (loft/document/row_transcript.py), which owns the answer's wire and
refuses a segment the contract cannot read.

Nothing is guessed at: a missing row, a row claimed twice, a kind outside the
vocabulary, or an interjection point that names no row refuses the whole answer.
A refusal is loud and visible; a half-read page is never presented as read
(MULTI-DOC-IMPORT-PRD R7: nothing unconfirmed is treated as the document's
words, and the machine's own answer is the raw stage, not the truth)."""

from __future__ import annotations

from loft.document.transcript.strip_code_fence import strip_code_fence
from loft.document.transcript.transcript import Transcript
from loft.document.transcript.transcript_error import TranscriptError

__all__ = ["strip_code_fence", "Transcript", "TranscriptError"]
