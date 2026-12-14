"""The store's validity gates — what `loft verify --gates` re-checks.

The write seam promises things a reader can lose without a witness: a content
blob is its sha, a confirmed document names the live item it was confirmed
into, and every event says who acted — a person the store holds, or one of the
reserved machine ids. The gate reads the projections and the log and reports
what no longer holds (TECHSPEC/05 §18.12).

The export-side gates — draft exclusion, the published text, the release
manifest — stay with the exporter's own verification.
"""

from __future__ import annotations

import hashlib

from loft.live.store import LiveStore
from loft.live.tables import ContentTable, DocumentsTable, EventsTable, ItemsTable, PeopleTable


class Gates:
    """The store's own validity: content shas, document authority, attribution."""

    # the machine ids an event may name (TECHSPEC/05 §18.3); a person-shaped
    # label on machine work is not one of them
    RESERVED_ACTORS = ("pipeline", "sync", "import")

    def __init__(self, store: LiveStore) -> None:
        self.store: LiveStore = store

    def findings(self) -> tuple[str, ...]:
        """Every promise the store no longer keeps, as the operator's sentences."""
        return (*self._content(), *self._documents(), *self._attribution())

    def _content(self) -> list[str]:
        """Every byte-backed blob hashes to its sha; a path-backed row carries
        its bytes in the archive, not the store."""
        findings: list[str] = []
        for row in ContentTable(self.store.connection).with_bytes():
            sha = str(row["sha256"])
            data = row["bytes"]
            if data is not None and hashlib.sha256(bytes(data)).hexdigest() != sha:
                findings.append(f"content {sha} does not match its bytes")
        return findings

    def _attribution(self) -> list[str]:
        """Every event names who acted: a person the store holds, or a reserved
        machine id. A machine event under a person-shaped label is anonymous
        work; a person id the store has lost is a dangling attribution."""
        findings: list[str] = []
        people = PeopleTable(self.store.connection)
        for row in EventsTable(self.store.connection).actors():
            actor, kind = str(row["actor_id"]), str(row["actor_kind"])
            if kind not in ("person", "system"):
                findings.append(f"event actor {actor!r} has an unknown actor kind {kind!r}")
            elif kind == "system" and actor not in self.RESERVED_ACTORS:
                findings.append(f"event actor {actor!r} is a system id, but not a reserved one")
            elif kind == "person" and people.select(actor) is None:
                findings.append(f"event actor {actor} is not a person the store holds")
        return findings

    def _documents(self) -> list[str]:
        """A confirmed document names an item the store still holds and has not
        withdrawn; a review-stage document may name none yet."""
        findings: list[str] = []
        items = ItemsTable(self.store.connection)
        for row in DocumentsTable(self.store.connection).confirmed():
            document_id, item_id = str(row["document_id"]), str(row["item_id"] or "")
            if not item_id:
                findings.append(f"document {document_id} is confirmed without an item")
                continue
            item = items.select(item_id)
            if item is None:
                findings.append(
                    f"document {document_id} is confirmed into item {item_id}, which the store does not hold"
                )
            elif str(item["status"]) == "deleted":
                findings.append(f"document {document_id} is confirmed into item {item_id}, which is deleted")
        return findings
