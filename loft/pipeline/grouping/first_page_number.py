"""first_page_number."""

from __future__ import annotations

import re

_PAGE_NUMBER = re.compile(r"^\s*(?:page\s*)?(\d{1,3})\s*[.)]?\s*$", re.IGNORECASE)


def first_page_number(text: str | None) -> int | None:
    """A page's first line that is a page number — "2", "page 2", "2."
    (the model's corrected text; photo pages have none). None when the
    line is not a plain number, so a date or a greeting never fires."""
    if not text:
        return None
    first = text.split("\n", 1)[0].strip()
    m = _PAGE_NUMBER.match(first)
    return int(m.group(1)) if m else None
