"""ReviewRow."""

from __future__ import annotations

from typing import ClassVar

from loft.live.review_map import decision_disposition
from loft.live.review_row.review_decision_row import ReviewDecisionRow
from loft.live.review_row.review_message_row import ReviewMessageRow
from loft.live.review_row.review_rows import ReviewRows
from loft.live.review_row.review_session_row import ReviewSessionRow
from loft.records.decision_basis import DecisionBasis
from loft.records.records import Session


class ReviewRow:
    """The review session's row mapping — kind, subject, actor and ordinals."""

    KIND: ClassVar[dict[str, str]] = {"import-review": "import"}
    SUBJECT_KIND: ClassVar[str] = "batch"
    SYSTEM_ACTOR: ClassVar[str] = "import"
    DECISION_SUBJECT: ClassVar[str] = "person"

    @classmethod
    def thinking_key(cls, attempt: int, message: int) -> str:
        return f"{attempt}:{message}"

    @classmethod
    def build(cls, session: Session, thinking: dict[str, str]) -> ReviewRows:
        """Map the old session's attempts to the target rows, in order."""
        messages: list[ReviewMessageRow] = []
        decisions: list[ReviewDecisionRow] = []
        for attempt_index, attempt in enumerate(session.attempts):
            for message_index, message in enumerate(attempt.messages):
                messages.append(
                    ReviewMessageRow(
                        session_id=session.id,
                        ordinal=len(messages) + 1,
                        role=message.role,
                        actor_person_id=None,
                        text=message.text,
                        thinking_sha=thinking.get(cls.thinking_key(attempt_index, message_index)),
                        at=message.when,
                    )
                )
            for decision in attempt.decisions:
                mapped_decision = decision_disposition(
                    decision.decision,
                    DecisionBasis.from_dict(decision.basis) if decision.basis else None,
                )
                decisions.append(
                    ReviewDecisionRow(
                        session_id=session.id,
                        ordinal=len(decisions) + 1,
                        subject_kind=cls.DECISION_SUBJECT,
                        subject_id=decision.person_id,
                        decision=mapped_decision.decision,
                        basis=mapped_decision.basis.to_dict() if mapped_decision.basis else None,
                        actor_person_id=cls.SYSTEM_ACTOR,
                        at=decision.when,
                    )
                )
        return ReviewRows(
            session=ReviewSessionRow(
                session_id=session.id,
                kind=cls.KIND.get(session.kind, session.kind),
                subject_kind=cls.SUBJECT_KIND,
                subject_id=None,
                actor_person_id=cls.SYSTEM_ACTOR,
                status=session.status,
                current_attempt=cls._current_attempt(session),
                closed_at=cls._closed_at(session),
            ),
            messages=tuple(messages),
            decisions=tuple(decisions),
        )

    @classmethod
    def _current_attempt(cls, session: Session) -> int | None:
        """The attempt in progress, as the target column names it. The old
        session's ``current`` is the next person to review — the review
        queue, which C1's claims carry, not an attempt."""
        attempts = session.attempts
        if session.status == "pending" and attempts and not attempts[-1].finished:
            return len(attempts)
        return None

    @classmethod
    def _closed_at(cls, session: Session) -> str | None:
        """When a finished session last spoke; a pending session is open."""
        if session.status != "reviewed":
            return None
        whens = [
            entry
            for attempt in session.attempts
            for entry in [m.when for m in attempt.messages] + [d.when for d in attempt.decisions]
        ]
        return next((when for when in reversed(whens) if when), None)
