"""reading_blob."""

from __future__ import annotations

from typing import Any


def reading_blob(
    page: str,
    # lucidlint: ignore record-shape the reading blob wire the page event persists
    raw: dict[str, Any],
    # lucidlint: ignore record-shape the reading blob wire the page event persists
    words: list[dict[str, Any]],
    *,
    rotation: int,
    revision: int,
    # lucidlint: ignore record-shape the reading blob wire the page event persists
) -> dict[str, Any]:
    """The full-reading blob: the old reading's lines plus its words, with the
    page's applied orientation and revision named as the target's fields."""
    blob = dict(raw)
    blob["page"] = page
    blob["rotation"] = rotation
    blob["revision"] = revision
    blob.setdefault("width", 0)
    blob.setdefault("height", 0)
    blob.setdefault("lines", [])
    blob["words"] = words
    blob.setdefault("corrected", "")
    return blob
