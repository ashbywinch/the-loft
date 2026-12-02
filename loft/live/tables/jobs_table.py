"""The operational job rows."""

from __future__ import annotations

import sqlite3

from loft.live.tables.table import Table


class JobsTable(Table):
    """The operational job rows."""

    TABLE = "jobs"
    ID_COLUMN = "job_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "job_id",
        "kind",
        "entity_kind",
        "entity_id",
        "status",
        "attempts",
        "lease_owner",
        "lease_until",
        "last_error",
        "event_seq",
        "updated_at",
    )

    def latest(self, entity_kind: str, entity_id: str) -> sqlite3.Row | None:
        """The most recent job for one entity — the page's current job."""
        return self.connection.execute(
            f"""SELECT {", ".join(self.COLUMNS)} FROM jobs
                WHERE entity_kind = ? AND entity_id = ? ORDER BY event_seq DESC LIMIT 1""",
            (entity_kind, entity_id),
        ).fetchone()

    def running(self) -> list[sqlite3.Row]:
        """Every job still running — the restart demotion's input."""
        return self.connection.execute(
            f"SELECT {', '.join(self.COLUMNS)} FROM jobs WHERE status = 'running' ORDER BY event_seq"
        ).fetchall()

    def latest_for_batch(self, batch_id: str) -> list[sqlite3.Row]:
        """The latest job for every page of one batch."""
        columns = ", ".join(self.COLUMNS)
        return self.connection.execute(
            f"""SELECT {columns} FROM (
                 SELECT {columns}, ROW_NUMBER() OVER (PARTITION BY entity_id ORDER BY event_seq DESC) AS rank
                 FROM jobs WHERE entity_kind = 'page' AND entity_id LIKE ?
               ) WHERE rank = 1 ORDER BY entity_id""",
            (f"{batch_id}/%",),
        ).fetchall()
