"""The identity tables as the live store publishes them.

The compatibility exporters write these tables and the projection's read view
reads them, so the builder lives here once — a table the read side publishes
cannot differ from the table the write side exports.
"""

from __future__ import annotations

from loft.live.protocols import IdentityStore
from tools.records import OrgsTable, PeopleTable, PlacesTable, ThemesTable


def people_table(store: IdentityStore) -> PeopleTable:
    """The people table and its relationship edges, rejected records gone."""
    # deferred: the compat package exports these tables, so importing its
    # legacy mappers at module load is a cycle (the exporter -> this module ->
    # the exporter's package)
    # lucidlint: ignore inline-import the cycle is the reason; the mappers are cheap
    from loft.live.compat.legacy_person import legacy_person

    # lucidlint: ignore inline-import the cycle is the reason; the mappers are cheap
    from loft.live.compat.legacy_relationship import legacy_relationship

    losers = store.aliases.losers("person")
    people = [
        legacy_person(person)
        for person in store.people.all()
        if person.status != "rejected" and person.id not in losers
    ]
    edges = [legacy_relationship(edge) for edge in store.relationships.all() if edge.status != "rejected"]
    # lucidlint: ignore record-shape the _people row wire; the keys are the table's columns
    return PeopleTable.from_dict({"people": people, "relationships": edges})


def places_table(store: IdentityStore) -> PlacesTable:
    # lucidlint: ignore inline-import the compat package imports this module
    from loft.live.compat.legacy_place import legacy_place

    return PlacesTable.from_dict(
        {"places": [legacy_place(place) for place in store.places.all() if place.status != "rejected"]}
    )


def orgs_table(store: IdentityStore) -> OrgsTable:
    # lucidlint: ignore inline-import the compat package imports this module
    from loft.live.compat.legacy_org import legacy_org

    return OrgsTable.from_dict({"orgs": [legacy_org(org) for org in store.orgs.all() if org.status != "rejected"]})


def themes_table(store: IdentityStore) -> ThemesTable:
    # lucidlint: ignore inline-import the compat package imports this module
    from loft.live.compat.legacy_theme import legacy_theme

    # lucidlint: ignore inline-import the compat package imports this module
    from loft.live.compat.theme_status import theme_status

    return ThemesTable.from_dict(
        {"themes": [legacy_theme(theme) for theme in store.themes.all() if theme_status(theme) != "rejected"]}
    )
