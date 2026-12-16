"""The event log: the append, the entity's head and the rebuild scans."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class EventsTable(Table):
    """The event log: the append, the entity's head and the rebuild scans."""

    TABLE = "events"
    ID_COLUMN = "event_id"
    VERSION_COLUMN = None
    GENERATED = frozenset({"seq"})
    COLUMNS = (
        "seq",
        "event_id",
        "change_id",
        "entity_kind",
        "entity_id",
        "event_no",
        "entity_version",
        "event_type",
        "payload",
        "payload_schema",
        "recorded_at",
        "actor_kind",
        "actor_id",
        "command_id",
        "app_version",
        "prev_hash",
        "hash",
    )

    def head(self, entity_kind: str, entity_id: str) -> sqlite3.Row | None:
        """The entity's latest event — its event_no and hash (the chain's head)."""
        return self.connection.execute(
            """SELECT event_no, hash FROM events
               WHERE entity_kind = ? AND entity_id = ?
               ORDER BY seq DESC LIMIT 1""",
            (entity_kind, entity_id),
        ).fetchone()

    def all_by_seq(self) -> list[sqlite3.Row]:
        """Every event in sequence order — the chain check and the backup's log leg."""
        return self.connection.execute(f"SELECT {', '.join(self.COLUMNS)} FROM events ORDER BY seq").fetchall()

    def for_entity(self, entity_kind: str, entity_id: str) -> list[sqlite3.Row]:
        """One entity's events, in sequence order."""
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM events
                WHERE entity_kind = ? AND entity_id = ? ORDER BY seq""",
            (entity_kind, entity_id),
        ).fetchall()

    def for_kind(self, entity_kind: str) -> list[sqlite3.Row]:
        """Every event of one kind, in sequence order."""
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM events
                WHERE entity_kind = ? ORDER BY seq""",
            (entity_kind,),
        ).fetchall()

    def kinds(self) -> set[str]:
        """Every entity kind the log holds — the projection-coverage gate's read."""
        rows = self.connection.execute("SELECT DISTINCT entity_kind FROM events").fetchall()
        return {str(row["entity_kind"]) for row in rows}

    def actors(self) -> list[sqlite3.Row]:
        """Every distinct actor the log names — the attribution gate's read."""
        return self.connection.execute(
            "SELECT DISTINCT actor_kind, actor_id FROM events ORDER BY actor_kind, actor_id"
        ).fetchall()

    def for_change(self, change_id: str) -> list[sqlite3.Row]:
        """One change's events, in sequence order — the withdrawal's target."""
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM events
                WHERE change_id = ? ORDER BY seq""",
            (change_id,),
        ).fetchall()

    def for_release(self, app_version: str) -> list[sqlite3.Row]:
        """One build's events, in sequence order — the release withdrawal's target."""
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM events
                WHERE app_version = ? ORDER BY seq""",
            (app_version,),
        ).fetchall()

    def for_kinds(self, *entity_kinds: str) -> list[sqlite3.Row]:
        """Every event of several kinds, in sequence order."""
        marks = ", ".join("?" for _ in entity_kinds)
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM events
                WHERE entity_kind IN ({marks}) ORDER BY seq""",
            tuple(entity_kinds),
        ).fetchall()

    def latest_payload(self, entity_kind: str, entity_id: str) -> str | None:
        """The entity's latest event payload, or None when it has no event."""
        row = self.connection.execute(
            """SELECT payload FROM events
               WHERE entity_kind = ? AND entity_id = ?
               ORDER BY seq DESC LIMIT 1""",
            (entity_kind, entity_id),
        ).fetchone()
        return None if row is None else str(row["payload"])

    def command_received(self, command_id: str) -> bool:
        """Whether the command's `received` event is already in the log."""
        row = self.connection.execute(
            """SELECT 1 FROM events
               WHERE entity_kind = 'command' AND entity_id = ? AND event_type = 'received'
               LIMIT 1""",
            (command_id,),
        ).fetchone()
        return row is not None

    def command_resolution(self, command_id: str) -> sqlite3.Row | None:
        """The command's terminal marker (`applied` or `rejected`), if any."""
        return self.connection.execute(
            """SELECT event_type, payload, seq FROM events
               WHERE entity_kind = 'command' AND entity_id = ?
                 AND event_type IN ('applied', 'rejected')
               ORDER BY seq LIMIT 1""",
            (command_id,),
        ).fetchone()

    def max_seq(self) -> int:
        """The log's high-water mark — the export's `exported_through`."""
        return int(self.connection.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0])

    def after(self, seq: int) -> list[sqlite3.Row]:
        """The events after a cursor, in sequence order — the projector's queue."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM events WHERE seq > ? ORDER BY seq",
            (seq,),
        ).fetchall()

    def hash_rows(self) -> list[sqlite3.Row]:
        """Each entity's head hash, in sequence order — the manifest's heads."""
        return self.connection.execute("SELECT entity_kind, entity_id, hash FROM events ORDER BY seq").fetchall()
