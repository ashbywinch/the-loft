"""The surfacing quote — the document's own sentence that names the subject.

This is the evidence a claim shows (PRD §9 R2): a line of the transcription,
verbatim, never the model's paraphrase or note. A model's suggested quote is
only a HINT — it is used when it is found in the text, and discarded when it
is not, so an invented sentence can never become evidence.

Page markers between pages are dropped, and a routing header or salutation
is its own unit: "From: Aria & Jack Barlow" is the evidence Aria exists when
the body names her only as "she".
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence

# A page marker line the transcription may carry between pages: "— page 2 —",
# "Page 2", "[Page 2 of 4]", "== page 3 ==". It separates units and is never
# quoted itself.
_PAGE_MARKER = re.compile(
    r"^[\s\-–—=_*~\[\](){}]*page\s*\d+(?:\s*(?:of|/)\s*\d+)?[\s\-–—=_*~\[\](){}]*$",
    re.IGNORECASE,
)

_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")

# A routing header or salutation is its own unit even without a blank line
# after it: "To: Meg Barlow" must never be joined to the letter's opening.
_HEADER = re.compile(r"^(?:(?:from|to|sent|date|subject)\s*:|dear\b)", re.IGNORECASE)

# A decorated page marker inside a line ("We swam at — page 2 — Mallowfield")
# is a page break, not the letter's words: it is replaced by a space before
# the line is quoted. A marker on its own line is dropped whole.
_INLINE_MARKER = re.compile(
    r"\s*[—–=~*]{1,}\s*page\s*\d+(?:\s*(?:of|/)\s*\d+)?\s*[—–=~*]{1,}\s*",
    re.IGNORECASE,
)

# A name's title is not the subject: "Mrs Quinn" may appear as "Quinn", never
# as every "Mrs" line in the letter.
_TITLES = frozenset({"mr", "mrs", "miss", "ms", "dr", "sir", "lady", "lord"})


def surfacing_quote(text: str, names: Sequence[str], hint: str = "") -> str:
    """The first line of *text* naming one of *names*, verbatim.

    ``hint`` is the model's suggested wording: trusted only when it appears
    in a line verbatim (case-insensitive), never when it is a paraphrase.
    Returns "" when the text names none of the candidates — the caller says
    so plainly rather than asserting a quote it does not have.
    """
    units = list(_units(text))
    if not units:
        return ""
    candidates = _candidates(names)
    normalized_hint = " ".join(hint.split())
    if normalized_hint:
        for unit in units:
            if normalized_hint.casefold() in unit.casefold() and any(_names(unit, name) for name in candidates):
                return unit
    for unit in units:
        if any(_names(unit, name) for name in candidates):
            return unit
    return ""


def _candidates(names: Sequence[str]) -> list[str]:
    """The names to search for, most specific first: each name whole, then its
    own words — "Aria Barlow" finds the document's "Aria". A candidate is
    searched once, however many names state it."""
    out: list[str] = []
    seen: set[str] = set()
    for name in names:
        stripped = " ".join(name.split())
        if not stripped:
            continue
        words = [word for word in stripped.split() if len(word.rstrip(".")) >= 2 and word.casefold() not in _TITLES]
        candidates = [stripped]
        if len(words) > 1 or (words and words[0] != stripped):
            candidates += [word for word in words if word != stripped]
        for candidate in candidates:
            if candidate.casefold() not in seen:
                seen.add(candidate.casefold())
                out.append(candidate)
    return out


def _units(text: str) -> Iterator[str]:
    """The text's quotable units — sentences, page markers gone.

    A hard-wrapped line is joined with its continuation (a line that does not
    end a sentence and whose next line starts lower-case), so a transcription's
    line breaks do not cut the sentence; a routing header or salutation still
    stands alone.
    """
    lines = [" ".join(raw_line.split()) for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    buffer = ""
    for line in lines:
        if _PAGE_MARKER.fullmatch(line):
            # a marker on its own line separates pages but never cuts a
            # sentence: the buffer carries on across it
            continue
        line = " ".join(_INLINE_MARKER.sub(" ", line).split())
        if not line:
            # a blank line is a paragraph break — the buffer is its own unit
            if buffer:
                yield from _sentences(buffer)
                buffer = ""
            continue
        if _HEADER.match(line):
            if buffer:
                yield from _sentences(buffer)
                buffer = ""
            yield line
            continue
        if buffer and _continues(buffer, line):
            buffer = f"{buffer} {line}"
            continue
        if buffer:
            yield from _sentences(buffer)
        buffer = line
    if buffer:
        yield from _sentences(buffer)


def _continues(previous: str, following: str) -> bool:
    """Is *following* a hard-wrapped continuation of *previous*?

    A sentence ends at its terminal punctuation; a line ending in a comma,
    dash or colon continues (even before a capitalised name), and a line
    ending in a word continues when the next line starts lower-case.
    """
    if previous[-1] in ".!?;":
        return False
    if previous[-1] in ",-–—:":
        return True
    return following[:1].islower()


def _sentences(line: str) -> Iterator[str]:
    for sentence in _SENTENCE_BREAK.split(line):
        sentence = " ".join(sentence.split())
        if sentence:
            yield sentence


def _names(unit: str, name: str) -> bool:
    """Does the unit name the subject — whole words, any case?"""
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", unit, re.IGNORECASE) is not None
