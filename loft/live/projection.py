"""The projection base — one table's rows and the version read they share.

A projection is the row-mapping half of a repository: it names its table's
gateway and its record type, and it maps the gateway's rows to records. The
routine SQL lives on the gateway; a projection adds only the row mapper and the
named statements its record family needs, through the gateways it owns. Every
versioned projection reads its current version the same way, so that read is on
the gateway and delegated here once.
"""

from __future__ import annotations

import sqlite3

from loft.live.tables import Table


class Projection[RecordT, TableT: Table]:
    """One table's rows: its connection, its gateway and its record mapper."""

    TABLE_CLASS: type[TableT]

    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection: sqlite3.Connection = connection
        self.table: TableT = self.TABLE_CLASS(connection)

    def current_version(self, record_id: str) -> int | None:
        """The row's version, or None when the row does not exist."""
        return self.table.current_version(record_id)
