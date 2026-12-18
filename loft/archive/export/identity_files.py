"""IdentityFiles."""

from __future__ import annotations

from dataclasses import dataclass

from loft.archive.export.table_json import TableJson


@dataclass(frozen=True)
class IdentityFiles:
    """The human archive's five identity tables — one published file each."""

    people: TableJson
    places: TableJson
    orgs: TableJson
    themes: TableJson
    relationships: TableJson

    def files(self) -> tuple[tuple[str, TableJson], ...]:
        """Each table's file name and content, in write order."""
        return (
            ("people", self.people),
            ("places", self.places),
            ("orgs", self.orgs),
            ("themes", self.themes),
            ("relationships", self.relationships),
        )
