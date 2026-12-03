"""ReviewProjection."""

from __future__ import annotations

import json
import sqlite3

from loft.live.errors import StaleVersion
from loft.live.person_row import RowPosition
from loft.live.projection import Projection
from loft.live.review_row.review_decision_row import ReviewDecisionRow
from loft.live.review_row.review_message_row import ReviewMessageRow
from loft.live.review_row.review_rows import ReviewRows
from loft.live.review_row.review_session_row import ReviewSessionRow
from loft.live.tables import ReviewDecisionsTable, ReviewMessagesTable, ReviewSessionsTable


class ReviewProjection(Projection[ReviewSessionRow, ReviewSessionsTable]):
    """One connection's review rows: the reader and the guarded writer."""

    TABLE_CLASS = ReviewSessionsTable
    messages_table: ReviewMessagesTable
    decisions_table: ReviewDecisionsTable

    def __init__(self, connection: sqlite3.Connection) -> None:
        super().__init__(connection)
        self.messages_table = ReviewMessagesTable(connection)
        self.decisions_table = ReviewDecisionsTable(connection)

    def get(self, session_id: str) -> ReviewSessionRow | None:
        row = self.table.select(session_id)
        if row is None:
            return None
        return ReviewSessionRow(
            session_id=row["session_id"],
            kind=row["kind"],
            subject_kind=row["subject_kind"],
            subject_id=row["subject_id"],
            actor_person_id=row["actor_person_id"],
            status=row["status"],
            current_attempt=row["current_attempt"],
            closed_at=row["closed_at"],
            version=row["version"],
        )

    def messages(self, session_id: str) -> tuple[ReviewMessageRow, ...]:
        rows = self.messages_table.for_session(session_id)
        return tuple(
            ReviewMessageRow(
                session_id=row["session_id"],
                ordinal=row["ordinal"],
                role=row["role"],
                actor_person_id=row["actor_person_id"],
                text=row["text"],
                thinking_sha=row["thinking_sha"],
                at=row["at"],
                event_seq=row["event_seq"],
            )
            for row in rows
        )

    def decisions(self, session_id: str) -> tuple[ReviewDecisionRow, ...]:
        rows = self.decisions_table.for_session(session_id)
        return tuple(
            ReviewDecisionRow(
                session_id=row["session_id"],
                ordinal=row["ordinal"],
                subject_kind=row["subject_kind"],
                subject_id=row["subject_id"],
                decision=row["decision"],
                basis=json.loads(row["basis_json"]) if row["basis_json"] else None,
                actor_person_id=row["actor_person_id"],
                at=row["at"],
                event_seq=row["event_seq"],
            )
            for row in rows
        )

    def thinking_sha(self, session_id: str, ordinal: int) -> str | None:
        return self.messages_table.thinking_sha(session_id, ordinal)

    def write(self, rows: ReviewRows, position: RowPosition, *, base: int | None) -> None:
        """Upsert the session and replace its transcript and decisions."""
        values = (
            rows.session.session_id,
            rows.session.kind,
            rows.session.subject_kind,
            rows.session.subject_id,
            rows.session.actor_person_id,
            rows.session.status,
            rows.session.current_attempt,
            rows.session.closed_at,
            position.version,
            position.event_no,
            position.event_seq,
            position.updated_at,
        )
        if not self.table.upsert(values, base=base):
            raise StaleVersion(current=self.get(rows.session.session_id), base=base)
        self._write_messages(rows.session.session_id, rows.messages, position.event_seq)
        self._write_decisions(rows.session.session_id, rows.decisions, position.event_seq)

    def _write_messages(self, session_id: str, messages: tuple[ReviewMessageRow, ...], event_seq: int) -> None:
        self.messages_table.clear_for_session(session_id)
        for message in messages:
            self.messages_table.insert(
                (
                    message.session_id,
                    message.ordinal,
                    message.role,
                    message.actor_person_id,
                    message.text,
                    message.thinking_sha,
                    message.at,
                    event_seq,
                )
            )

    def _write_decisions(self, session_id: str, decisions: tuple[ReviewDecisionRow, ...], event_seq: int) -> None:
        self.decisions_table.clear_for_session(session_id)
        for decision in decisions:
            self.decisions_table.insert(
                (
                    decision.session_id,
                    decision.ordinal,
                    decision.subject_kind,
                    decision.subject_id,
                    decision.decision,
                    json.dumps(decision.basis, sort_keys=True) if decision.basis else None,
                    decision.actor_person_id,
                    decision.at,
                    event_seq,
                )
            )
