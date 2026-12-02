"""What makes a claim exist — the document's own words, or the family's own
words for something they raised.

The quote is the surfacing sentence: the document's line that names the
subject (``pipeline.identify.surfacing``), never the model's note. A
document claim whose text holds no quotable line carries an empty quote —
the surface says the document names the subject without a line to show,
instead of borrowing the machine's wording.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, cast

from tools.records import is_valid_record_id

EvidenceKind = Literal["document", "family"]

EVIDENCE_KINDS = frozenset({"document", "family"})


@dataclass(frozen=True)
class Evidence:
    """The words a claim rests on — a document quote, or the family's."""

    kind: EvidenceKind
    item_id: str | None
    quote: str

    def __post_init__(self) -> None:
        if self.kind not in EVIDENCE_KINDS:
            raise ValueError(f"unknown evidence kind: {self.kind!r}")
        if self.kind == "document":
            if self.item_id is None or not is_valid_record_id(self.item_id):
                raise ValueError("a document's evidence names its item")
        elif self.item_id is not None:
            raise ValueError("the family's own words are not a document's")
        if self.kind == "family" and not self.quote.strip():
            raise ValueError("the family's evidence is their words")

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Evidence:
        """The evidence a wire record states."""
        kind = str(raw.get("kind", ""))
        if kind not in EVIDENCE_KINDS:
            raise ValueError(f"unknown evidence kind: {kind!r}")
        item_id = raw.get("item_id")
        return cls(
            kind=cast(EvidenceKind, kind),
            item_id=str(item_id) if item_id else None,
            quote=str(raw.get("quote", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        """The evidence as its wire record."""
        return {"kind": self.kind, "item_id": self.item_id, "quote": self.quote}
