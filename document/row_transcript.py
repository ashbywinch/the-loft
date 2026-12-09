"""One row's transcript: the rows the model's answer covered, what the writing
is, what it says, and — for an interjection — the row and the word it goes
after.

The page is read by showing the model the page with its rows numbered — one
number per row — and asking for the writing of each numbered row. The answer is
a list of segments, and this is one of them; its wire is that answer's own JSON
object: ``rows``, ``type``, ``transcript``, and, on an interjection,
``interjection_after`` (the target row) and ``interjection_after_text`` (the
words immediately before the point, quoted from that row; absent when the model
cannot place the point).

`from_dict` is the whole contract — a segment that is not an object, names no
rows, names a row outside the page or twice, carries a type outside the
vocabulary, carries no transcript, or carries an interjection point where there
is no interjection is refused, never half-read. The reading's own row number is
the context `from_dict` needs: `index` is the segment's place in the answer (so a
refusal names WHICH segment) and `rows` is the highest row number the answer
was asked about (so a refusal can say a row is outside the page).

An EMPTY transcript is the model saying it cannot read that row. That is a fact
about the page, not a malformed answer: it is recorded as unread (no text, and
nothing unconfirmed is treated as the document's words) and the reviewer is
shown the row. A row ABSENT from the answer is still a refusal — that is a
partial read pretending to be a whole one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar


@dataclass(frozen=True)
class RowTranscript:
    """One row's transcript: what it says, what it is, and — when it is an
    interjection — the row it goes into and the words it follows.

    `rows` are the numbered rows this transcript covers (a body row is one; a
    small aside may be several). `interjection_after` and
    `interjection_after_text` are set together on an interjection only: the
    target row, and the words immediately before the point (None when the model
    could not place the point).
    """

    rows: tuple[int, ...]
    text: str  # "" when the model could not read the row: unread, never text
    kind: str
    interjection_after: int | None
    interjection_after_text: str | None = None

    # What a segment of writing can be. `rule` is absent on purpose: a rule is a
    # detector artefact, not writing, and it carries no transcript.
    _KINDS: ClassVar[tuple[str, ...]] = ("body", "interjection", "marginalia", "note")

    @classmethod
    def from_dict(cls, raw: dict[str, Any], *, index: int, rows: int) -> RowTranscript:
        """The transcript a model answer's record describes, read against the
        answer it came in (`index`) and the page it answers about (`rows`, the
        highest row number that was numbered)."""
        if not isinstance(raw, dict):
            raise ValueError(f"transcript {index} is not an object: {raw!r}")
        numbers = raw.get("rows")
        if not isinstance(numbers, list) or not numbers:
            raise ValueError(f"transcript {index} names no rows: {raw!r}")
        if any(not isinstance(number, int) or not 1 <= number <= rows for number in numbers):
            raise ValueError(f"transcript {index} names a row outside 1..{rows}: {numbers!r}")
        if len(set(numbers)) != len(numbers):
            raise ValueError(f"transcript {index} repeats a row: {numbers!r}")
        kind = raw.get("type")
        if kind not in cls._KINDS:
            raise ValueError(f"reading {index}: unknown type {kind!r} (not {cls._KINDS})")
        text = raw.get("transcript")
        if not isinstance(text, str):
            raise ValueError(f"transcript {index} has no transcript: {raw!r}")
        return cls(
            rows=tuple(numbers),
            text=text.strip(),
            kind=kind,
            interjection_after=_interjection_after(raw.get("interjection_after"), kind, index=index, rows=rows),
            interjection_after_text=_interjection_after_text(raw.get("interjection_after_text"), kind, index=index),
        )

    def to_dict(self) -> dict[str, Any]:
        """The transcript as the answer's own record — the keys in the order the
        answer writes them, and no interjection point on writing that injects
        nowhere."""
        # lucidlint: ignore record-shape the wire renames kind -> type and text -> transcript; the class owns the record
        out: dict[str, Any] = {"rows": list(self.rows), "type": self.kind, "transcript": self.text}
        if self.interjection_after is not None:
            out["interjection_after"] = self.interjection_after
        if self.interjection_after_text is not None:
            out["interjection_after_text"] = self.interjection_after_text
        return out


def _interjection_after(after: Any, kind: str, *, index: int, rows: int) -> int | None:
    """The row an interjection goes into: required for an interjection, and
    forbidden on writing that goes nowhere."""
    if kind == "interjection":
        if not isinstance(after, int) or not 1 <= after <= rows:
            raise ValueError(f"transcript {index} is an interjection without a row to go into: {after!r}")
        return after
    if after is not None:
        raise ValueError(f"transcript {index} is {kind!r} and must carry no interjection point: {after!r}")
    return None


def _interjection_after_text(quote: Any, kind: str, *, index: int) -> str | None:
    """The words an interjection follows, quoted from its target row — absent
    (None) when the model could not place the point, and forbidden on writing
    that goes nowhere."""
    if kind != "interjection":
        if quote is not None:
            raise ValueError(f"transcript {index} is {kind!r} and must carry no interjection point: {quote!r}")
        return None
    if quote is None:
        return None
    if not isinstance(quote, str):
        raise ValueError(f"transcript {index} quotes no words to follow: {quote!r}")
    return quote.strip() or None
