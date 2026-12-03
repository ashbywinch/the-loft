"""The relationship edge rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class RelationshipsTable(Table):
    """The relationship edge rows."""

    TABLE = "relationships"
    ID_COLUMN = "relationship_id"
    COLUMNS = (
        "relationship_id",
        "a_kind",
        "a_id",
        "b_kind",
        "b_id",
        "kind",
        "label_a",
        "label_b",
        "date_json",
        "basis_json",
        "status",
        "version",
        "event_no",
        "event_seq",
        "updated_at",
    )
