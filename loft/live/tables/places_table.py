"""The place rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class PlacesTable(Table):
    """The place rows."""

    TABLE = "places"
    ID_COLUMN = "place_id"
    COLUMNS = (
        "place_id",
        "name",
        "note",
        "precision",
        "lat",
        "lng",
        "x",
        "y",
        "address",
        "status",
        "aliases_json",
        "basis_json",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )
