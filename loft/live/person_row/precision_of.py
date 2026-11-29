"""precision_of."""

from __future__ import annotations


def precision_of(text: str) -> str:
    return {4: "year", 7: "month", 10: "exact"}.get(len(text.strip()), "year")
