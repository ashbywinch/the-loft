"""IdentitySources."""

from __future__ import annotations

from dataclasses import dataclass

from tools.records import OrgsTable, PeopleTable, PlacesTable, ThemesTable


@dataclass(frozen=True)
class IdentitySources:
    """The archive's four identity tables, as the gate reads them."""

    people: PeopleTable
    places: PlacesTable
    orgs: OrgsTable
    themes: ThemesTable
