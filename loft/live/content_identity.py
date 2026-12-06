"""The content identity — what makes two backups "the same archive".

A backup is the truth layer: the event log, the content store and the schema.
Two nights with no new events, no new content and no schema change are the
same archive, however different their wall-clock timestamps are. The identity
is deliberately built only from those stable facts; the generated manifests'
`exported_at` and the operational `sync_state` rows are not part of it.
"""

from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import dataclass

from loft.live.tables import ContentTable, EventsTable, SchemaMigrationsTable


@dataclass(frozen=True)
class ContentIdentity:
    """The archive's stable identity at a point in the log."""

    content_id: str
    exported_through: int
    last_event_at: str

    @classmethod
    def of(cls, connection: sqlite3.Connection) -> ContentIdentity:
        """Hash the schema, the hash-chained events and the content shas."""
        digest = hashlib.sha256()
        version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        digest.update(f"schema:{version}".encode())
        for row in SchemaMigrationsTable(connection).all_by_version():
            digest.update(f"{row['version']}:{row['sql_sha256']}".encode())
        events = EventsTable(connection).all_by_seq()
        for event in events:
            digest.update(f"{event['seq']}:{event['hash']}".encode())
        for row in ContentTable(connection).all_by_sha():
            digest.update(str(row["sha256"]).encode())
        exported_through = int(events[-1]["seq"]) if events else 0
        last_event_at = str(events[-1]["recorded_at"]) if events else ""
        return cls(content_id=digest.hexdigest(), exported_through=exported_through, last_event_at=last_event_at)
