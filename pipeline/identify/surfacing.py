"""The surfacing quote — the document's own line that names the subject.

The transcription is line-structured: one line per line of the page. A quote
is therefore one of those lines, verbatim. No sentence re-segmentation is
attempted — joining or splitting the document's lines by punctuation guesses
could put words in its mouth, and a fragment of a real line is still the
document's own words.

Two things are not the document's words and are removed: a page marker (a
line of its own, or a decorated marker inside a line), and the model's
suggestion unless it is found verbatim in a line that also names the subject.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Sequence

# A page marker: "— page 2 —", "Page 2", "[Page 2 of 4]", "== page 3 ==".
# It is not the document's words, so it is never quoted.
_PAGE_MARKER = re.compile(
    r"^[\s\-–—=_*~\[\](){}]*page\s*\d+(?:\s*(?:of|/)\s*\d+)?[\s\-–—=_*~\[\](){}]*$",
    re.IGNORECASE,
)

# The same marker inside a line ("We swam at — page 2 — Mallowfield.") is a
# page break in the middle of the document's line: it is removed before the
# line is quoted.
_INLINE_MARKER = re.compile(
    r"\s*[—–=~*]{1,}\s*page\s*\d+(?:\s*(?:of|/)\s*\d+)?\s*[—–=~*]{1,}\s*",
    re.IGNORECASE,
)

# A name's title or suffix is not the subject: "Mrs Quinn" may appear as
# "Quinn", and "Jack Barlow Jr" as "Jack" or "Barlow".
_NOT_A_NAME = frozenset({"mr", "mrs", "miss", "ms", "dr", "sir", "lady", "lord", "jr", "sr", "ii", "iii", "iv"})


def surfacing_quote(text: str, names: Sequence[str], hint: str = "") -> str:
    """The first line of *text* naming one of *names*, verbatim.

    ``hint`` is the model's suggested wording: trusted only when it appears
    in a line that also names the subject, never when it is a paraphrase.
    Returns "" when the document names none of the candidates — the caller
    says so plainly rather than asserting a quote it does not have.
    """
    lines = list(_lines(text))
    candidates = _candidates(names)
    normalized_hint = " ".join(hint.split())
    if normalized_hint:
        folded_hint = _fold(normalized_hint)
        for line in lines:
            if folded_hint in _fold(line) and _names_subject(line, candidates):
                return line
    return next((line for line in lines if _names_subject(line, candidates)), "")


def _lines(text: str) -> Iterator[str]:
    """The document's lines, whitespace-normalised; blanks and page markers
    are not lines of the document."""
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = " ".join(raw_line.split())
        if not line or _PAGE_MARKER.fullmatch(line):
            continue
        line = " ".join(_INLINE_MARKER.sub(" ", line).split())
        if line:
            yield line


def _candidates(names: Sequence[str]) -> list[str]:
    """The names to search for, most specific first: each name whole, then the
    words of a longer or titled name — "Aria Barlow" finds the document's
    "Aria". A candidate is searched once, however many names state it."""
    out: list[str] = []
    seen: set[str] = set()
    for name in names:
        stripped = " ".join(name.split())
        if not stripped:
            continue
        for candidate in (stripped, *_name_words(stripped)):
            if candidate.casefold() not in seen:
                seen.add(candidate.casefold())
                out.append(candidate)
    return out


def _name_words(name: str) -> list[str]:
    """The words of a name to search for individually.

    A multi-word name contributes its words; a titled name ("Mrs Quinn")
    contributes its remainder, so the surname can match alone. A single word,
    or a single-letter initial, contributes nothing — the whole name is
    already the one candidate.
    """
    words = [word for word in name.split() if len(word.rstrip(".")) >= 2 and word.casefold() not in _NOT_A_NAME]
    if len(words) > 1:
        return [word for word in words if word != name]
    if words and words[0] != name:
        return [words[0]]
    return []


def _names_subject(line: str, candidates: Sequence[str]) -> bool:
    """Does the line name one of the subject's names?"""
    return any(_names(line, candidate) for candidate in candidates)


def _names(line: str, name: str) -> bool:
    """Does the line contain the name as whole words, any case and accent?"""
    return re.search(rf"(?<!\w){re.escape(_fold(name))}(?!\w)", _fold(line)) is not None


def _fold(text: str) -> str:
    """Lower-case and strip diacritics, so a document's spelling and the
    record's match ("Jose" finds "José")."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))
