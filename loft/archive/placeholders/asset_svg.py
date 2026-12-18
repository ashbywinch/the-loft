"""One of an item's assets is missing from the archive — which stand-in it gets."""

from __future__ import annotations

import html

from loft.archive.placeholders.object import PlaceholderObject
from loft.archive.placeholders.paper import PlaceholderPaper
from loft.archive.placeholders.photo import PlaceholderPhoto
from loft.records.records import Item


def asset_svg(item: Item, filename: str) -> str:
    """The stand-in for one missing asset of *item* — the shape follows the
    item's type, the label comes from the item's own data: a ``demo`` field
    marks stand-in text that is not attested (fictional/demo content), and
    everything else falls back to the item's real title. Never the item's
    id — the engine is family-agnostic."""
    label = html.escape(str(item.raw.get("demo") or item.title), quote=True)
    if item.type == "letter":
        return PlaceholderPaper(_letter_page_no(filename), len(item.assets)).svg()
    if item.type == "object":
        return PlaceholderObject(label, item.date).svg()
    return PlaceholderPhoto(label).svg()


def _letter_page_no(filename: str) -> int:
    """The page number in a 'letter-03.jpg' asset name, or 1 for non-page
    letter assets (envelopes, backs)."""
    try:
        return int(filename.split("-")[1].split(".")[0])
    except (IndexError, ValueError):
        return 1
