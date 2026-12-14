"""The store's validity gates — what `loft verify --gates` re-checks.

The write seam promises two things a reader can lose without a witness: a
content blob is its sha, and a confirmed document names the live item it was
confirmed into. The gate reads the projections and reports what no longer
holds (TECHSPEC/05 §18.12).

The export-side gates — draft exclusion, the published text, the release
manifest — stay with the exporter's own verification.
"""

from __future__ import annotations

import hashlib

from loft.live.store import LiveStore
from loft.live.tables import ContentTable, DocumentsTable, ItemsTable


class Gates:
    """The store's own validity: content shas and document authority."""

    def __init__(self, store: LiveStore) -> None:
        self.store: LiveStore = store

    def findings(self) -> tuple[str, ...]:
        """Every promise the store no longer keeps, as the operator's sentences."""
        return (*self._content(), *self._documents())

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
