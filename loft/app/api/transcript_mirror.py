"""Mirror the D1 session log into the canonical SQLite transcript."""

from __future__ import annotations

from loft.app.api.local_service import LocalService
from loft.app.api.remote_outbox import RemoteOutbox


class TranscriptMirror:
    """Pull D1 messages after the local cursor, apply them through the service, advance.

    A message is applied idempotently by ``(session_id, ordinal)``; the cursor
    advances only after the service accepted the message, so a crash replays
    safely."""

    def __init__(self, outbox: RemoteOutbox, service: LocalService) -> None:
        self.outbox: RemoteOutbox = outbox
        self.service: LocalService = service

    def sync(self) -> int:
        """Mirror every D1 message after the cursor; return how many were pulled."""
        cursor = self.service.messages_cursor()
        count = 0
        for message in self.outbox.messages(cursor):
            self.service.mirror_message(message)
            self.service.advance_messages_cursor(message.seq)
            count += 1
        return count
