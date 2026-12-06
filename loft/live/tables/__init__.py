"""The table gateways — one class per table, the SQL seam of `loft/live/`.

Every table the store reads or writes has one gateway: the routine CRUD is
generated from the class's `TABLE`, `COLUMNS`, `ID_COLUMN`, `VERSION_COLUMN`
and `CONFLICT_COLUMNS`; a non-routine query is a named method on the table that
owns it. Projections keep their row mappers and call the gateway; collections,
the store, the verifier and the backup do the same.

`Tables.ALL` is the family; `Tables.by_name` resolves a schema table name to
its gateway (the projection digest and the backup's contract counts walk it).
"""

from __future__ import annotations

from typing import ClassVar

from loft.live.tables.accounts_table import AccountsTable
from loft.live.tables.aliases_table import AliasesTable
from loft.live.tables.assets_table import AssetsTable
from loft.live.tables.batches_table import BatchesTable
from loft.live.tables.claims_table import ClaimsTable
from loft.live.tables.commands_table import CommandsTable
from loft.live.tables.content_table import ContentTable
from loft.live.tables.document_pages_table import DocumentPagesTable
from loft.live.tables.documents_table import DocumentsTable
from loft.live.tables.events_table import EventsTable
from loft.live.tables.item_assets_table import ItemAssetsTable
from loft.live.tables.item_content_table import ItemContentTable
from loft.live.tables.item_refs_table import ItemRefsTable
from loft.live.tables.items_table import ItemsTable
from loft.live.tables.jobs_table import JobsTable
from loft.live.tables.orgs_table import OrgsTable
from loft.live.tables.page_row_links_table import PageRowLinksTable
from loft.live.tables.page_rows_table import PageRowsTable
from loft.live.tables.pages_table import PagesTable
from loft.live.tables.people_table import PeopleTable
from loft.live.tables.person_residences_table import PersonResidencesTable
from loft.live.tables.places_table import PlacesTable
from loft.live.tables.readings_table import ReadingsTable
from loft.live.tables.relationships_table import RelationshipsTable
from loft.live.tables.review_decisions_table import ReviewDecisionsTable
from loft.live.tables.review_messages_table import ReviewMessagesTable
from loft.live.tables.review_sessions_table import ReviewSessionsTable
from loft.live.tables.row_adjustments_table import RowAdjustmentsTable
from loft.live.tables.row_checks_table import RowChecksTable
from loft.live.tables.scans_table import ScansTable
from loft.live.tables.schema_migrations_table import SchemaMigrationsTable
from loft.live.tables.search_docs_table import SearchDocsTable
from loft.live.tables.search_table import SearchTable
from loft.live.tables.sync_state_table import SyncStateTable
from loft.live.tables.table import Table
from loft.live.tables.theme_items_table import ThemeItemsTable
from loft.live.tables.themes_table import ThemesTable
from loft.live.tables.withdrawals_table import WithdrawalsTable


class Tables:
    """The gateway family: every table's class, resolved by its schema name."""

    ALL: ClassVar[tuple[type[Table], ...]] = (
        EventsTable,
        ContentTable,
        SchemaMigrationsTable,
        ItemsTable,
        ItemRefsTable,
        ItemAssetsTable,
        ItemContentTable,
        AssetsTable,
        PeopleTable,
        PersonResidencesTable,
        PlacesTable,
        OrgsTable,
        ThemesTable,
        ThemeItemsTable,
        RelationshipsTable,
        DocumentsTable,
        DocumentPagesTable,
        BatchesTable,
        ScansTable,
        ReviewSessionsTable,
        ClaimsTable,
        PagesTable,
        PageRowsTable,
        PageRowLinksTable,
        RowChecksTable,
        ReadingsTable,
        RowAdjustmentsTable,
        ReviewMessagesTable,
        ReviewDecisionsTable,
        AliasesTable,
        WithdrawalsTable,
        CommandsTable,
        JobsTable,
        SyncStateTable,
        AccountsTable,
        SearchDocsTable,
    )

    @classmethod
    def by_name(cls, name: str) -> type[Table]:
        """The gateway class for a schema table name."""
        for table in cls.ALL:
            if name == table.TABLE:
                return table
        raise KeyError(f"no table gateway for {name!r}")


__all__ = [
    "Tables",
    "AccountsTable",
    "AliasesTable",
    "AssetsTable",
    "BatchesTable",
    "ClaimsTable",
    "CommandsTable",
    "ContentTable",
    "DocumentPagesTable",
    "DocumentsTable",
    "EventsTable",
    "ItemAssetsTable",
    "ItemContentTable",
    "ItemRefsTable",
    "ItemsTable",
    "JobsTable",
    "OrgsTable",
    "PageRowLinksTable",
    "PageRowsTable",
    "PagesTable",
    "PeopleTable",
    "PersonResidencesTable",
    "PlacesTable",
    "ReadingsTable",
    "RelationshipsTable",
    "ReviewDecisionsTable",
    "ReviewMessagesTable",
    "ReviewSessionsTable",
    "RowAdjustmentsTable",
    "RowChecksTable",
    "ScansTable",
    "SchemaMigrationsTable",
    "SearchDocsTable",
    "SearchTable",
    "SyncStateTable",
    "Table",
    "ThemeItemsTable",
    "ThemesTable",
    "WithdrawalsTable",
]
