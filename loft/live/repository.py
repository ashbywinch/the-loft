"""The repository base — the read seam every live collection shares.

A repository is the public collection for one record family: `store.batches`
reads it, `change.batches` writes it. The read half is the same for every
family — `get` delegates to the projection, `require` turns absence into the
repository's NotFound — so it lives here, and the subclasses name their
projection and their family. The write half stays with the subclass: it owns
the family's payload, event kind and projection write.
"""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any, ClassVar

from loft.live.errors import NotFound

if TYPE_CHECKING:
    from loft.live.change import Change


class Repository[RecordT]:
    """The collection read seam: `get` and `require` over a projection."""

    PROJECTION: ClassVar[Any]
    KIND: ClassVar[str]

    def __init__(self, connection: sqlite3.Connection, change: Change | None = None) -> None:
        self.connection: sqlite3.Connection = connection
        self.projection: Any = self.PROJECTION(connection)
        self.change: Change | None = change

    def get(self, record_id: str) -> RecordT | None:
        return self.projection.get(record_id)

    def require(self, record_id: str) -> RecordT:
        record = self.get(record_id)
        if record is None:
            raise NotFound(f"no {self.KIND} {record_id}")
        return record
