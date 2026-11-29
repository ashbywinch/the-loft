"""ReviewProjection."""

from __future__ import annotations

import json
import sqlite3
from typing import ClassVar

from loft.live.errors import StaleVersion
from loft.live.person_row import RowPosition
from loft.live.review_row.review_decision_row import ReviewDecisionRow
from loft.live.review_row.review_message_row import ReviewMessageRow
from loft.live.review_row.review_rows import ReviewRows
from loft.live.review_row.review_session_row import ReviewSessionRow


class ReviewProjection:
    """One connection's review rows: the reader and the guarded writer."""

    COLUMNS: ClassVar[tuple[str, ...]] = (
        "session_id",
        "kind",
        "subject_kind",
        "subject_id",
        "actor_person_id",
        "status",
        "current_attempt",
        "closed_at",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection: sqlite3.Connection = connection

    def current_version(self, session_id: str) -> int | None:
        row = self.connection.execute(
            "SELECT version FROM review_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        return None if row is None else int(row["version"])

    def get(self, session_id: str) -> ReviewSessionRow | None:
        row = self.connection.execute("SELECT * FROM review_sessions WHERE session_id = ?", (session_id,)).fetchone()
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
        rows = self.connection.execute(
            """SELECT session_id, ordinal, role, actor_person_id, text, thinking_sha, at, event_seq
               FROM review_messages WHERE session_id = ? ORDER BY ordinal""",
            (session_id,),
        ).fetchall()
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
        rows = self.connection.execute(
            """SELECT session_id, ordinal, subject_kind, subject_id, decision, basis_json,
                      actor_person_id, at, event_seq
               FROM review_decisions WHERE session_id = ? ORDER BY ordinal""",
            (session_id,),
        ).fetchall()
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
        row = self.connection.execute(
            "SELECT thinking_sha FROM review_messages WHERE session_id = ? AND ordinal = ?",
            (session_id, ordinal),
        ).fetchone()
        return None if row is None else row["thinking_sha"]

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
        placeholders = ", ".join("?" for _ in values)
        assignments = ", ".join(f"{column} = excluded.{column}" for column in self.COLUMNS if column != "session_id")
        cursor = self.connection.execute(
            f"""INSERT INTO review_sessions ({", ".join(self.COLUMNS)}) VALUES ({placeholders})
                ON CONFLICT (session_id) DO UPDATE SET {assignments}
                WHERE review_sessions.version IS ?""",
            (*values, base),
        )
        if cursor.rowcount == 0:
            raise StaleVersion(current=self.get(rows.session.session_id), base=base)
        self._write_messages(rows.session.session_id, rows.messages, position.event_seq)
        self._write_decisions(rows.session.session_id, rows.decisions, position.event_seq)

    def _write_messages(self, session_id: str, messages: tuple[ReviewMessageRow, ...], event_seq: int) -> None:
        self.connection.execute("DELETE FROM review_messages WHERE session_id = ?", (session_id,))
        for message in messages:
            self.connection.execute(
                """INSERT INTO review_messages (session_id, ordinal, role, actor_person_id, text,
                                                thinking_sha, at, event_seq)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    message.session_id,
                    message.ordinal,
                    message.role,
                    message.actor_person_id,
                    message.text,
                    message.thinking_sha,
                    message.at,
                    event_seq,
                ),
            )

    def _write_decisions(self, session_id: str, decisions: tuple[ReviewDecisionRow, ...], event_seq: int) -> None:
        self.connection.execute("DELETE FROM review_decisions WHERE session_id = ?", (session_id,))
        for decision in decisions:
            self.connection.execute(
                """INSERT INTO review_decisions (session_id, ordinal, subject_kind, subject_id,
                                                 decision, basis_json, actor_person_id, at, event_seq)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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
                ),
            )
