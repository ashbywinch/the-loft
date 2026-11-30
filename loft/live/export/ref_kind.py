"""RefKind."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RefKind:
    """One reference kind: the store collection it lives in and the label
    attribute the publication carries (a person/place/org's name, a
    theme/item's title)."""

    kind: str
    collection: str
    label: str
