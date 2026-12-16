"""The document commands: the review outcome and the reopen claim."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from loft.live.claim_row import ClaimOpening
from loft.live.errors import Conflict
from loft.live.outbox.command_request import CommandRequest

OUTCOMES = frozenset({"confirmed", "rejected", "deferred"})


class DocumentCommands:
    """Apply one document command inside its change."""

    def __init__(self, change: Any, request: CommandRequest) -> None:
        self.change: Any = change
        self.request: CommandRequest = request

    def run(self) -> None:
        if self.request.kind == "document.review":
            self.review()
        elif self.request.kind == "document.reopen":
            self.reopen()
        else:
            raise ValueError(f"unknown document command kind: {self.request.kind!r}")

    def review(self) -> None:
        outcome = self.request.payload.get("outcome")
        if outcome not in OUTCOMES:
            raise ValueError(f"unknown document review outcome: {outcome!r}")
        note = self.request.payload.get("note")
        if note is not None and not isinstance(note, str):
            raise ValueError("a document review note must be a string")
        document = self.change.documents.require(self.request.target_id)
        pages = tuple(link.page_id for link in self.change.documents.pages(document.document_id))
        if outcome == "deferred":
            return
        if outcome == "rejected":
            if document.status != "rejected":
                updated = replace(
                    document,
                    status="rejected",
                    item_id=None,
                    text_sha=None,
                    confirmed_at=None,
                )
                self.change.documents.save(updated, pages, base=document.version)
            self._resolve_claims()
            return
        if not document.item_id or self.change.items.get(document.item_id) is None:
            raise Conflict(f"document {document.document_id} has no item to confirm")
        if document.status != "confirmed":
            updated = replace(
                document,
                status="confirmed",
                confirmed_at=document.confirmed_at or datetime.now(UTC).isoformat(),
            )
            self.change.documents.save(updated, pages, base=document.version)
        self._resolve_claims()

    def _resolve_claims(self) -> None:
        for claim in self.change.claims.for_origin("document", self.request.target_id):
            if claim.is_open:
                self.change.claims.resolve(claim.claim_id)

    def reopen(self) -> None:
        document = self.change.documents.require(self.request.target_id)
        if document.status != "review":
            pages = tuple(link.page_id for link in self.change.documents.pages(document.document_id))
            document = self.change.documents.save(
                replace(document, status="review"),
                pages,
                base=document.version,
            )
        existing = self.change.claims.open_for("document", document.document_id)
        if existing is None:
            self.change.claims.open_claim(
                ClaimOpening(
                    origin_kind="document",
                    origin_id=document.document_id,
                    subject_kind="document",
                    subject_id=document.document_id,
                    phase="disposition",
                    evidence=f"reopened {document.document_id}",
                )
            )
