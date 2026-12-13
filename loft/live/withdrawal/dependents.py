"""The links a withdrawn create leaves behind — the operator's list.

A record the bad change created is tombstoned; the links later changes made
to it are not reverted with it, because each belongs to another change
(TECHSPEC/05 §18.7). The plan lists them in `needs_attention` — the operator
relinks or removes them — and nothing is silently retargeted.

The families are the projection's own links: an item's refs, its comment
anchor and its kept extraction matches; a theme's curated list; the
relationship and residence edges; the document that confirmed an item; the
review queue's open claim; and a later merge's redirect.
"""

from __future__ import annotations

import json
import sqlite3

from loft.live.tables import (
    AliasesTable,
    ClaimsTable,
    DocumentsTable,
    ItemRefsTable,
    ItemsTable,
    PersonResidencesTable,
    RelationshipsTable,
    ThemeItemsTable,
)


class Dependents:
    """Every projected link that points at one record, as operator sentences."""

    # an item's extraction states its kind in the singular; these are the
    # kinds the published projection resolves a match against
    EXTRACTION_KINDS = ("person", "place", "org", "theme", "item")

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection: sqlite3.Connection = connection
        self._unmapped: list[sqlite3.Row] | None = None

    def of(self, entity_kind: str, entity_id: str, *, exclude: frozenset[tuple[str, str]]) -> tuple[str, ...]:
        """The links to one record, minus the holders the plan removes — a
        link whose holder is tombstoned with the change goes with it. A holder
        the plan restores stays listed: its own restore is the only proof the
        link is gone, and a missed link breaks the next publish."""
        found: list[str] = []
        found.extend(self._refs(entity_kind, entity_id, exclude))
        found.extend(self._anchors(entity_kind, entity_id, exclude))
        found.extend(self._edges(entity_kind, entity_id, exclude))
        found.extend(self._residences(entity_kind, entity_id, exclude))
        found.extend(self._themes(entity_kind, entity_id, exclude))
        found.extend(self._documents(entity_kind, entity_id, exclude))
        found.extend(self._claims(entity_kind, entity_id))
        found.extend(self._alias(entity_kind, entity_id))
        return tuple(dict.fromkeys(found))

    def _refs(self, kind: str, entity_id: str, exclude: frozenset[tuple[str, str]]) -> list[str]:
        """The items whose refs name the record."""
        return [
            f"item {item_id} still names {kind} {entity_id}"
            for item_id in ItemRefsTable(self.connection).for_ref(kind, entity_id)
            if ("item", item_id) not in exclude
        ]

    def _anchors(self, kind: str, entity_id: str, exclude: frozenset[tuple[str, str]]) -> list[str]:
        """The items whose payload links the record outside `item_refs`: a
        comment anchor, or a kept chat extraction the review left ticked."""
        found: list[str] = []
        if self._unmapped is None:
            self._unmapped = ItemsTable(self.connection).unmapped()
        for row in self._unmapped:
            item_id = str(row["item_id"])
            if ("item", item_id) in exclude:
                continue
            extra = json.loads(row["extra_json"] or "{}")
            if kind == "item" and str(extra.get("comment_on") or "") == entity_id:
                found.append(f"item {item_id} still comments on item {entity_id}")
            if kind not in self.EXTRACTION_KINDS:
                continue
            for extraction in (extra.get("chat") or {}).get("extractions") or []:
                if extraction.get("on") is False:
                    continue
                if str(extraction.get("kind") or "") == kind and str(extraction.get("match") or "") == entity_id:
                    found.append(f"item {item_id}'s kept extraction still matches {kind} {entity_id}")
                    break
        return found

    def _edges(self, kind: str, entity_id: str, exclude: frozenset[tuple[str, str]]) -> list[str]:
        """The relationship edges naming the record."""
        return [
            f"relationship {relationship_id} still names {kind} {entity_id}"
            for relationship_id in (
                str(row["relationship_id"]) for row in RelationshipsTable(self.connection).for_endpoint(kind, entity_id)
            )
            if ("relationship", relationship_id) not in exclude
        ]

    def _residences(self, kind: str, entity_id: str, exclude: frozenset[tuple[str, str]]) -> list[str]:
        """The people whose residence names the place."""
        if kind != "place":
            return []
        return [
            f"person {person_id}'s residence still names place {entity_id}"
            for person_id in (
                str(row["person_id"]) for row in PersonResidencesTable(self.connection).for_place(entity_id)
            )
            if ("person", person_id) not in exclude
        ]

    def _themes(self, kind: str, entity_id: str, exclude: frozenset[tuple[str, str]]) -> list[str]:
        """The themes whose curated list names the item."""
        if kind != "item":
            return []
        return [
            f"theme {theme_id} still lists item {entity_id}"
            for theme_id in (str(row["theme_id"]) for row in ThemeItemsTable(self.connection).for_item(entity_id))
            if ("theme", theme_id) not in exclude
        ]

    def _documents(self, kind: str, entity_id: str, exclude: frozenset[tuple[str, str]]) -> list[str]:
        """The documents confirmed into the item."""
        if kind != "item":
            return []
        return [
            f"document {document_id} still confirms item {entity_id}"
            for document_id in (str(row["document_id"]) for row in DocumentsTable(self.connection).for_item(entity_id))
            if ("document", document_id) not in exclude
        ]

    def _claims(self, kind: str, entity_id: str) -> list[str]:
        """The review queue's open claims naming the record."""
        return [
            f"claim {claim_id} is open on {kind} {entity_id}"
            for claim_id in (
                str(row["claim_id"]) for row in ClaimsTable(self.connection).open_for_subject(kind, entity_id)
            )
        ]

    def _alias(self, kind: str, entity_id: str) -> list[str]:
        """A later merge's redirect, which would resolve the removed id away."""
        survivor = AliasesTable(self.connection).survivor(kind, entity_id)
        return [] if survivor is None else [f"a merge still redirects {kind} {entity_id} to {survivor}"]
