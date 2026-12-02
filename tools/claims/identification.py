"""The claim's identity phase — who or what the subject is.

Three answers, the plan's vocabulary: ``resolved`` (an existing archive
record), ``described`` (the family's own words: "my cousin Pearl") or
``unresolved`` ("I don't know who that is"). The machine's proposal is not
an answer: a claim arrives with no identification, and only the family's
reply fills it.

(The stage-7 pass's reading is ``pipeline.identification.Identification`` —
the document's people and places as the model read them. This is the
review's answer to one claim's identity question.)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, cast

from tools.records import is_valid_record_id

IdentificationKind = Literal["resolved", "described", "unresolved"]

IDENTIFICATION_KINDS = frozenset({"resolved", "described", "unresolved"})


@dataclass(frozen=True)
class Identification:
    """One claim's identity answer — a record, the family's description, or
    an honest uncertainty."""

    kind: IdentificationKind
    record_id: str | None = None
    description: str | None = None

    def __post_init__(self) -> None:
        if self.kind not in IDENTIFICATION_KINDS:
            raise ValueError(f"unknown identification kind: {self.kind!r}")
        match self.kind:
            case "resolved":
                if self.record_id is None or not is_valid_record_id(self.record_id):
                    raise ValueError("a resolved identification names its record")
                if (self.description or "").strip():
                    raise ValueError("a resolved identification is not also a description")
            case "described":
                if not (self.description or "").strip():
                    raise ValueError("a described identification carries the family's words")
                if self.record_id is not None:
                    raise ValueError("a described identification names no record")
            case "unresolved":
                if self.record_id is not None or (self.description or "").strip():
                    raise ValueError("an unresolved identification answers neither")

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Identification:
        """The answer a wire record states."""
        kind = str(raw.get("kind", ""))
        if kind not in IDENTIFICATION_KINDS:
            raise ValueError(f"unknown identification kind: {kind!r}")
        record_id = raw.get("record_id")
        description = raw.get("description")
        return cls(
            kind=cast(IdentificationKind, kind),
            record_id=str(record_id) if record_id else None,
            description=str(description) if description else None,
        )

    def to_dict(self) -> dict[str, Any]:
        """The answer as its wire record."""
        return {"kind": self.kind, "record_id": self.record_id, "description": self.description}
