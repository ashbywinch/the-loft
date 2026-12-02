"""What a claim asserts — the existence of an entity, a fact about one, a
relation between them, an event, or a story.

A compound assertion ("they were married in the village church") decomposes
into its components before it becomes a claim (INGEST-PLAN slice 4); each
component is this record.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, cast

from tools.claims.entity_ref import EntityRef

AssertionKind = Literal["existence", "fact", "relation", "event", "story"]

ASSERTION_KINDS = frozenset({"existence", "fact", "relation", "event", "story"})


@dataclass(frozen=True)
class Assertion:
    """One thing the document or the family says the record should hold."""

    kind: AssertionKind
    subject: EntityRef | None = None
    predicate: str | None = None
    objects: tuple[EntityRef, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in ASSERTION_KINDS:
            raise ValueError(f"unknown assertion kind: {self.kind!r}")
        match self.kind:
            case "existence":
                if self.subject is None:
                    raise ValueError("an existence claim needs its subject")
                if self.predicate or self.objects:
                    raise ValueError("an existence claim asserts the subject and nothing more")
            case "fact":
                if self.subject is None or not (self.predicate or "").strip():
                    raise ValueError("a fact claim needs its subject and its predicate")
            case "relation":
                if self.subject is None or not self.objects:
                    raise ValueError("a relation claim needs its subject and the entities it relates")
            case "event":
                if not (self.predicate or "").strip():
                    raise ValueError("an event claim needs its predicate")
            case "story":
                pass

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> Assertion:
        """The assertion a wire record states."""
        kind = str(raw.get("kind", ""))
        if kind not in ASSERTION_KINDS:
            raise ValueError(f"unknown assertion kind: {kind!r}")
        subject = raw.get("subject")
        objects = raw.get("objects") or []
        if not isinstance(objects, list) or not all(isinstance(entry, dict) for entry in objects):
            raise ValueError("an assertion's objects must be a list of references")
        return cls(
            kind=cast(AssertionKind, kind),
            subject=EntityRef.from_dict(subject) if isinstance(subject, dict) else None,
            predicate=raw.get("predicate"),
            objects=tuple(EntityRef.from_dict(entry) for entry in objects),
        )

    def to_dict(self) -> dict[str, Any]:
        """The assertion as its wire record."""
        return {
            "kind": self.kind,
            "subject": self.subject.to_dict() if self.subject is not None else None,
            "predicate": self.predicate,
            "objects": [entity.to_dict() for entity in self.objects],
        }
