"""CompatibilityExport."""

from __future__ import annotations

from typing import Any

from loft.archive.archive import Archive
from loft.archive.compat_proposed import ProposedCompatibility
from loft.archive.export.identity_tables import orgs_table, people_table, places_table, themes_table
from loft.live.protocols import IdentityStore


class CompatibilityExport:
    """Rewrite the old-shape identity tables and proposed queue from the live store."""

    def __init__(self, store: IdentityStore, archive: Archive) -> None:
        self.store: IdentityStore = store
        self.archive: Archive = archive
        self.queue: ProposedCompatibility = ProposedCompatibility(store, archive)

    def write(self) -> tuple[str, ...]:
        """Write every table whose content moved and maintain the queue files;
        return the tables written. Every table is built before the first write,
        so a record the old reader cannot parse leaves the tree untouched."""
        tables = (
            ("people", people_table(self.store)),
            ("places", places_table(self.store)),
            ("orgs", orgs_table(self.store)),
            ("themes", themes_table(self.store)),
        )
        written = tuple(name for name, table in tables if self._write(name, table))
        self.queue.write()
        return written

    def _write(self, name: str, table: Any) -> bool:
        current = self.archive.get_identity(name)
        if current is not None and current.to_dict() == table.to_dict():
            return False
        self.archive.save_identity(name, table)
        return True
