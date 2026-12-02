"""The page rows."""

from __future__ import annotations

from loft.live.tables.table import Table


class PagesTable(Table):
    """The page rows."""

    TABLE = "pages"
    ID_COLUMN = "page_id"
    VERSION_COLUMN = "revision"
    COLUMNS = (
        "page_id",
        "image_asset_id",
        "sha256",
        "revision",
        "rotation",
        "category",
        "status",
        "event_seq",
    )

    def bump_revision(self, page_id: str, revision: int, event_seq: int, *, base: int) -> int:
        """Advance the page's revision behind the guard; a zero-row result is stale."""
        cursor = self.connection.execute(
            "UPDATE pages SET revision = ?, event_seq = ? WHERE page_id = ? AND revision IS ?",
            (revision, event_seq, page_id, base),
        )
        return cursor.rowcount
