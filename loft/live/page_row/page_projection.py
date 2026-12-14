"""PageProjection."""

from __future__ import annotations

import sqlite3

from loft.live.errors import StaleVersion
from loft.live.page_row.adjustment_state import AdjustmentState
from loft.live.page_row.page_bundle import PageBundle
from loft.live.page_row.page_row import PageRow
from loft.live.page_row.page_state import PageState
from loft.live.page_row.reading_state import ReadingState
from loft.live.page_row.row_check import RowCheck
from loft.live.page_row.row_link import RowLink
from loft.live.person_row import RowPosition
from loft.live.projection import Projection
from loft.live.tables import (
    PageRowLinksTable,
    PageRowsTable,
    PagesTable,
    ReadingsTable,
    RowAdjustmentsTable,
    RowChecksTable,
)


class PageProjection(Projection[PageState, PagesTable]):
    """One connection's page rows: the reader and the guarded writer."""

    TABLE_CLASS = PagesTable
    readings: ReadingsTable
    rows_table: PageRowsTable
    adjustments: RowAdjustmentsTable
    checks_table: RowChecksTable
    links_table: PageRowLinksTable

    def __init__(self, connection: sqlite3.Connection) -> None:
        super().__init__(connection)
        self.readings = ReadingsTable(connection)
        self.rows_table = PageRowsTable(connection)
        self.adjustments = RowAdjustmentsTable(connection)
        self.checks_table = RowChecksTable(connection)
        self.links_table = PageRowLinksTable(connection)

    def get(self, page_id: str) -> PageState | None:
        row = self.table.select(page_id)
        if row is None:
            return None
        return PageState(
            page_id=row["page_id"],
            image_asset_id=row["image_asset_id"],
            sha256=row["sha256"],
            revision=row["revision"],
            rotation=row["rotation"],
            category=row["category"],
            status=row["status"],
            event_seq=row["event_seq"],
        )

    def reading(self, page_id: str) -> ReadingState | None:
        row = self.readings.for_page(page_id)
        if row is None:
            return None
        return ReadingState(
            page_id=row["page_id"],
            reading_sha=row["reading_sha"],
            corrected_sha=row["corrected_sha"],
            rows=row["rows"],
            words=row["words"],
            event_seq=row["event_seq"],
        )

    def rows(self, page_id: str) -> tuple[PageRow, ...]:
        rows = self.rows_table.for_page(page_id)
        return tuple(
            PageRow(
                page_id=row["page_id"],
                ordinal=row["ordinal"],
                source=row["source"],
                trust=row["trust"],
                text=row["text"],
                box=row["box"],
                kind=row["kind"],
                orientation=row["orientation"] or 0,
                revision=row["revision"],
                event_seq=row["event_seq"],
            )
            for row in rows
        )

    def adjustment(self, page_id: str) -> AdjustmentState | None:
        row = self.adjustments.for_page(page_id)
        if row is None:
            return None
        return AdjustmentState(
            page_id=row["page_id"], sha256=row["sha256"], updated_at=row["updated_at"], event_seq=row["event_seq"]
        )

    def checks(self, page_id: str) -> tuple[RowCheck, ...]:
        return tuple(
            RowCheck(
                page_id=row["page_id"],
                ordinal=row["ordinal"],
                reviewer_person_id=row["reviewer_person_id"],
                state=row["state"],
                at=row["at"],
                event_seq=row["event_seq"],
            )
            for row in self.checks_table.for_page(page_id)
        )

    def links(self, page_id: str) -> tuple[RowLink, ...]:
        return tuple(
            RowLink(
                page_id=row["page_id"],
                insertion_row=row["insertion_row"],
                target_row=row["target_row"],
                char_offset=row["char_offset"],
                state=row["state"],
                event_seq=row["event_seq"],
            )
            for row in self.links_table.for_page(page_id)
        )

    def write(self, bundle: PageBundle, position: RowPosition, *, base: int | None) -> None:
        """Write the page's aggregate.

        A restart is the other kind of write: the page row moves back to its
        image and the derived state is cleared (``_clear_stage_state``), with no
        reading, rows or correction to write."""
        values = (
            bundle.page.page_id,
            bundle.page.image_asset_id,
            bundle.page.sha256,
            position.version,
            bundle.page.rotation,
            bundle.page.category,
            bundle.page.status,
            position.event_seq,
        )
        if not self.table.upsert(values, base=base):
            raise StaleVersion(current=self.get(bundle.page.page_id), base=base)
        if bundle.restart:
            self._clear_stage_state(bundle.page.page_id)
            return
        if bundle.reading is not None:
            # a save that carries no reading (a status-only supersede) keeps
            # the page's reading and rows: the delete is the replacement's,
            # never the absence's
            self.readings.clear_for_page(bundle.page.page_id)
            self.readings.insert(
                (
                    bundle.reading.page_id,
                    bundle.reading.reading_sha,
                    bundle.reading.corrected_sha,
                    bundle.reading.rows,
                    bundle.reading.words,
                    position.event_seq,
                )
            )
        if bundle.reading is not None:
            self.rows_table.clear_for_page(bundle.page.page_id)
        for row in bundle.rows:
            self.rows_table.insert(
                (
                    row.page_id,
                    row.ordinal,
                    row.source,
                    row.trust,
                    row.text,
                    row.box,
                    row.kind,
                    row.orientation,
                    row.revision,
                    position.event_seq,
                )
            )
        # a save carries the page's whole correction: the one it names replaces
        # the old, and one it leaves out (a read, a rotation) clears it
        self.adjustments.clear_for_page(bundle.page.page_id)
        if bundle.adjustment is not None:
            self.adjustments.insert(
                (
                    bundle.adjustment.page_id,
                    bundle.adjustment.sha256,
                    bundle.adjustment.updated_at,
                    position.event_seq,
                )
            )
        # the reviewer's ticks and insertion links are the page's own child
        # state: the bundle carries all of them, so the write replaces them
        self.checks_table.clear_for_page(bundle.page.page_id)
        for check in bundle.checks:
            self.checks_table.insert(
                (
                    check.page_id,
                    check.ordinal,
                    check.reviewer_person_id,
                    check.state,
                    check.at,
                    position.event_seq,
                )
            )
        self.links_table.clear_for_page(bundle.page.page_id)
        for link in bundle.links:
            self.links_table.insert(
                (
                    link.link_id,
                    link.page_id,
                    link.insertion_row,
                    link.target_row,
                    link.char_offset,
                    link.state,
                    position.event_seq,
                )
            )

    def _clear_stage_state(self, page_id: str) -> None:
        """Drop everything a page's stages derived from its old image: the
        reading, its rows, the reviewer's drawn-lines correction, and their
        ticks and insertion links (they judged those rows)."""
        self.readings.clear_for_page(page_id)
        self.rows_table.clear_for_page(page_id)
        self.adjustments.clear_for_page(page_id)
        self.checks_table.clear_for_page(page_id)
        self.links_table.clear_for_page(page_id)

    def write_correction(
        self, page: PageState, adjustment: AdjustmentState, position: RowPosition, *, base: int
    ) -> None:
        """Record one correction: the page's revision moves and the drawn-lines
        row is upserted; the reading and its rows are left exactly as they are
        (the rows derive from the reading plus this blob). The upsert is one
        statement, so the projection never holds a page without its
        correction — whatever the caller's transaction boundary."""
        if self.table.bump_revision(page.page_id, position.version, position.event_seq, base=base) == 0:
            raise StaleVersion(current=self.get(page.page_id), base=base)
        self.adjustments.replace((adjustment.page_id, adjustment.sha256, adjustment.updated_at, position.event_seq))
