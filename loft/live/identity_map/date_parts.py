"""date_parts."""

from __future__ import annotations


def date_parts(date: str) -> dict[str, int]:
    """The year/month/day parts of an ISO date, as far as it goes."""
    text = str(date).strip()
    parts: dict[str, int] = {}
    if len(text) >= 4 and text[:4].isdigit():
        parts["year"] = int(text[:4])
    if len(text) >= 7 and text[5:7].isdigit() and text[4] == "-":
        parts["month"] = int(text[5:7])
    if len(text) >= 10 and text[8:10].isdigit() and text[7] == "-":
        parts["day"] = int(text[8:10])
    return parts
