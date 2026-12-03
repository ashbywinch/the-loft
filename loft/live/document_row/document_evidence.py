"""The item facts a document inherits from the item it became.

A confirmed document's facts are its item's: the title and the date the family
gave it. The import and the review's confirmation both map them into the
document row, so the mapping lives here once — a confirmation cannot record a
document whose facts disagree with its item.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from loft.live.identity_map import date_value


@dataclass(frozen=True)
class DocumentEvidence:
    """The item facts a boundary's document inherits (empty when it has no item)."""

    title: str | None = None
    date_json: str | None = None
    date: str | None = None
    date2: str | None = None
    date_precision: str | None = None


def evidence_of(item: Any) -> DocumentEvidence:
    """The document facts an item states; empty for a rejection (no item)."""
    if item is None:
        return DocumentEvidence()
    return DocumentEvidence(
        title=item.title,
        date_json=(
            json.dumps(
                date_value(item.date, item.date_precision, item.raw.get("date2")).to_dict(),
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
            )
            if item.date
            else None
        ),
        date=item.date or None,
        date2=str(item.raw.get("date2") or "") or None,
        date_precision=item.date_precision or None,
    )
