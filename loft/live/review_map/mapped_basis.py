"""MappedBasis."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MappedBasis:
    """The basis a live review row records: the assigned basis/confidence the
    migration gives an estimate, beside the reviewer's own words. A field the
    decision did not state stays absent from the wire."""

    basis: str = ""
    confidence: str = ""
    text: str = ""
    by: str = ""
    when: str = ""
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        """The row's basis column — only the fields the decision states."""
        return {
            key: value for key in ("basis", "confidence", "text", "by", "when", "note") if (value := getattr(self, key))
        }
