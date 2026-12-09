"""Where an interjection goes: the character offset in the target row's text
after the words the model quoted.

The model names the row an interjection goes into and quotes the words
immediately before the point, from that row's own text. The quote is matched
against the row's text at WORD boundaries: a quoted "Viols who" places the point
after that "who", never inside a word and never at an offset the reviewer cannot
point at. Case and the apostrophe's two spellings are matched loosely — the
model's quote is read as words, not as bytes.

A quote the row does not contain, or contains twice, places nothing: the target
row stands and the offset is left for the reviewer (VR21 — an unset point is
shown as unset, never guessed). A point that clears the bar is ``proposed``,
never ``confirmed``: the reviewer confirms it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# a word as a reader counts one: letters and digits, keeping the apostrophe
# inside ("don't", "Myra's"); the curly and straight spellings are one word
_WORD = re.compile(r"[A-Za-z0-9'’]+")


@dataclass(frozen=True)
class _Word:
    """One word of a text: where it starts and ends, and its matchable form."""

    start: int
    end: int
    form: str


def point_after(target: str, quote: str | None) -> int | None:
    """The offset in `target` just past the last word of `quote`, when the quote
    names exactly one run of the row's words; None when it names none or more
    than one (the point is then unset, for the reviewer to place)."""
    if not quote or not quote.strip():
        return None
    words = _words(target)
    wanted = [word.form for word in _words(quote)]
    if not wanted:
        return None
    starts = [index for index in range(len(words) - len(wanted) + 1) if _run(words, index, wanted)]
    if len(starts) != 1:
        return None
    return words[starts[0] + len(wanted) - 1].end


def _words(text: str) -> list[_Word]:
    """Every word of `text`: its span, and its case-folded form with the
    apostrophe normalised."""
    return [
        _Word(match.start(), match.end(), match.group(0).replace("’", "'").casefold()) for match in _WORD.finditer(text)
    ]


def _run(words: list[_Word], start: int, wanted: list[str]) -> bool:
    """Whether the words from `start` are exactly `wanted`."""
    return [word.form for word in words[start : start + len(wanted)]] == wanted
