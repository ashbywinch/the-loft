"""The search-document identity rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class SearchDocsTable(Table):
    """The search-document identity rows."""

    TABLE = "search_docs"
    ID_COLUMN = "doc_id"
    VERSION_COLUMN = None
    GENERATED = frozenset({"doc_id"})
    COLUMNS = (
        "doc_id",
        "entity_kind",
        "entity_id",
    )
