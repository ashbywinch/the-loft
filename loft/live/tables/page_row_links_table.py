"""The row-link rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class PageRowLinksTable(Table):
    """The row-link rows."""

    TABLE = "page_row_links"
    ID_COLUMN = "link_id"
    VERSION_COLUMN = None
    COLUMNS = (
        "link_id",
        "page_id",
        "insertion_row",
        "target_row",
        "char_offset",
        "state",
        "event_seq",
    )
