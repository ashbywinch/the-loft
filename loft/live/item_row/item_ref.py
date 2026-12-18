"""ItemRef."""

from __future__ import annotations

from dataclasses import dataclass

from loft.records.dated_fact import DatedFact


@dataclass(frozen=True)
class ItemRef:
    """One item → entity link, with the disposition and basis it was held with."""

    kind: str
    ref_id: str
    status: str
    date: DatedFact | None = None
    basis: dict[str, str] | None = None
