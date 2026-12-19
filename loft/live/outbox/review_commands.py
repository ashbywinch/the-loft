"""The remote import-review decision command: resolve the proposed person and
record the session decision in one change."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal, cast

from loft.live.errors import NotFound
from loft.live.outbox.command_request import CommandRequest
from loft.records.records import ReviewDecision

DECISIONS = frozenset({"attested", "estimated", "pending", "delete"})


class ReviewCommands:
    """Apply one import-review decision inside its change."""

    def __init__(self, change: Any, request: CommandRequest) -> None:
        self.change: Any = change
        self.request: CommandRequest = request

    def run(self) -> None:
        if self.request.kind != "review.decide":
            raise ValueError(f"unknown review command kind: {self.request.kind!r}")
        self.decide()

    def decide(self) -> None:
        payload = self.request.payload
        session_id = payload.get("session_id")
        if not isinstance(session_id, str) or not session_id.strip():
            raise ValueError("review.decide needs a session_id")
        person_id = payload.get("person_id", self.request.target_id)
        if not isinstance(person_id, str) or not person_id.strip():
            raise ValueError("review.decide needs a person_id")
        decision = payload.get("decision")
        if not isinstance(decision, str) or decision not in DECISIONS:
            raise ValueError(f"unknown review decision: {decision!r}")
        basis = payload.get("basis")
        if basis is not None and not isinstance(basis, dict):
            raise ValueError("review basis must be an object")
        when = payload.get("when")
        if not isinstance(when, str) or not when:
            when = datetime.now(UTC).date().isoformat()
        self.change.people.resolve(person_id, decision, basis)
        session = self.change.reviews.session(session_id)
        row = self.change.reviews.get(session_id)
        if session is None or row is None:
            raise NotFound(f"no import session {session_id}")
        pending = any(person.status == "proposed" for person in self.change.people.all())
        last = not pending
        updated = session.add_decision(
            ReviewDecision(
                person_id=person_id,
                decision=cast(Literal["attested", "estimated", "pending", "delete"], decision),
                when=when,
                basis=basis,
                last=last,
            )
        )
        if last and updated.status == "pending":
            updated = updated.completed()
        self.change.reviews.save(updated, base=row.version)
        if last:
            # Every import-review session reads the same proposed-people queue
            # (ReviewWrites.refresh): when no proposal remains, each pending
            # session is complete.
            for other_id in self.change.reviews.session_ids():
                if other_id == session_id:
                    continue
                other = self.change.reviews.session(other_id)
                other_row = self.change.reviews.get(other_id)
                if other is not None and other_row is not None and other.status == "pending":
                    self.change.reviews.save(other.completed(), base=other_row.version)
