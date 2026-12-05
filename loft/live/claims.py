"""The claims collection — the review queue (C1).

TECHSPEC/05 §18.7 and D28: the queue closes only when no claim is open for the
origin. A claim is opened for an import, a document, an unfinished memory or a
failed integrity check; resolving it closes that queue entry; a reopen resolves
the current claim and opens a new one, so the reopened work is its own row.
"""

from __future__ import annotations

import sqlite3
import uuid
from dataclasses import replace
from typing import TYPE_CHECKING

from loft.live.claim_row import ClaimOpening, ClaimPayload, ClaimProjection, ClaimState
from loft.live.content import ContentStore
from loft.live.errors import Conflict
from loft.live.repository import Repository

if TYPE_CHECKING:
    from loft.live.change import Change


class Claims(Repository[ClaimState]):
    """The review queue: read through the store, write through a change."""

    PROJECTION = ClaimProjection
    KIND = "claim"

    def __init__(self, connection: sqlite3.Connection, content: ContentStore, change: Change | None = None) -> None:
        self.content_store: ContentStore = content
        super().__init__(connection, change)

    # -- reads -------------------------------------------------------------

    def all(self) -> tuple[ClaimState, ...]:
        return self.projection.rows()

    def open_claims(self) -> tuple[ClaimState, ...]:
        """The queue — the claims still waiting on a reviewer, oldest first."""
        return self.projection.open()

    def for_origin(self, origin_kind: str, origin_id: str) -> tuple[ClaimState, ...]:
        return self.projection.for_origin(origin_kind, origin_id)

    def open_for(self, origin_kind: str, origin_id: str) -> ClaimState | None:
        """The origin's open claim, or None — one open claim per origin."""
        return next((claim for claim in self.for_origin(origin_kind, origin_id) if claim.is_open), None)

    def counts(self) -> dict[str, int]:
        """The open queue, counted by origin kind — the hub's numbers."""
        counts = dict.fromkeys(ClaimState.ORIGIN_KINDS, 0)
        for claim in self.open_claims():
            counts[claim.origin_kind] += 1
        return counts

    # -- writes ------------------------------------------------------------

    def open_claim(self, opening: ClaimOpening) -> ClaimState:
        """Open the origin's claim unless it already has an open one."""
        return self._open(opening)

    def resolve(self, claim_id: str) -> ClaimState:
        """Close one queue entry; an already-resolved claim is a no-op."""
        current = self.require(claim_id)
        if not current.is_open:
            return current
        return self._write(replace(current, state="resolved"), event_type="resolved")

    def reopen(self, claim_id: str) -> ClaimState:
        """Reopen the work: resolve the current claim and open a new one.

        A reopen is a new claim (D28), so the queue's history shows both the
        resolved entry and the work that replaced it."""
        current = self.require(claim_id)
        if current.is_open:
            current = self.resolve(claim_id)
        return self._open(
            ClaimOpening(
                origin_kind=current.origin_kind,
                origin_id=current.origin_id,
                subject_kind=current.subject_kind,
                subject_id=current.subject_id,
                phase=current.phase,
            ),
            evidence_sha=current.evidence_sha,
        )

    def _open(self, opening: ClaimOpening, *, evidence_sha: str | None = None) -> ClaimState:
        existing = self.open_for(opening.origin_kind, opening.origin_id)
        if existing is not None:
            return existing
        change = self._change()
        if evidence_sha is None:
            evidence_sha = (
                change.content.put(opening.evidence.encode("utf-8"), mime="text/plain") if opening.evidence else ""
            )
        claim = ClaimState(
            claim_id=f"claim-{uuid.uuid4().hex}",
            origin_kind=opening.origin_kind,
            origin_id=opening.origin_id,
            subject_kind=opening.subject_kind,
            subject_id=opening.subject_id,
            phase=opening.phase,
            state="open",
            evidence_sha=evidence_sha,
        )
        return self._write(claim, event_type="opened")

    def _write(self, claim: ClaimState, *, event_type: str) -> ClaimState:
        change = self._change()
        event = change.append(
            entity_kind="claim",
            entity_id=claim.claim_id,
            event_type=event_type,
            entity_version=None,
            payload=ClaimPayload(claim).to_json(),
        )
        saved = replace(claim, event_seq=int(event["seq"]))
        self.projection.write(saved, saved.event_seq)
        return saved

    def _change(self) -> Change:
        change = self.change
        if change is None:
            raise Conflict("claims need a change")
        return change
