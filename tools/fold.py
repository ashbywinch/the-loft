"""Case- and diacritic-folded text for name and word matching.

Lower-case and strip combining marks so a spelling typed without accents
matches the document's ("Jose" finds "José"). Punctuation is kept: an
apostrophe or hyphen is part of a name, and removing it would change what a
whole-word boundary means.
"""

from __future__ import annotations

import unicodedata


def fold(text: str) -> str:
    """The text lower-cased and with its diacritics stripped."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(char for char in decomposed if not unicodedata.combining(char))
