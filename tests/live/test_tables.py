"""The table gateways: the schema is the oracle, and the CRUD is the seam.

Every gateway declares its table's columns once. `test_every_gateway_matches_the_schema`
compares those declarations with `PRAGMA table_info` on a fresh in-memory store,
so a column added to `schema/*.sql` but not to its gateway (or the reverse) fails
here rather than drifting silently. The round-trip pins the generated
select/upsert/version/delete behaviour the projections rely on.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from loft.live.store import LiveStore
from loft.live.tables import ContentTable, JobsTable, PagesTable, Tables
from loft.live.verify import Projections

APP_VERSION = "test"
REPO = Path(__file__).resolve().parents[2]


def test_every_gateway_matches_the_schema() -> None:
    store = LiveStore.in_memory(app_version=APP_VERSION)
    try:
        for gateway in Tables.ALL:
            declared = store.connection.execute(f"PRAGMA table_info({gateway.TABLE})").fetchall()
            assert tuple(row["name"] for row in declared) == gateway.COLUMNS, gateway.TABLE
            assert gateway.ID_COLUMN in gateway.COLUMNS, gateway.TABLE
            if gateway.VERSION_COLUMN is not None:
                assert gateway.VERSION_COLUMN in gateway.COLUMNS, gateway.TABLE
            assert set(gateway.conflict_columns()) <= set(gateway.COLUMNS), gateway.TABLE
            assert set(gateway.GENERATED) <= set(gateway.COLUMNS), gateway.TABLE
    finally:
        store.close()


def test_every_projection_table_has_a_gateway() -> None:
    assert set(Projections.TABLES) <= {table.TABLE for table in Tables.ALL}


def test_projection_modules_hold_no_table_sql() -> None:
    """A projection maps rows; its table's routine SQL belongs to the gateway."""
    offenders: list[str] = []
    for path in sorted((REPO / "loft" / "live").rglob("*_projection.py")):
        text = path.read_text(encoding="utf-8")
        offenders.extend(
            f"{path.relative_to(REPO)}: {statement}"
            for statement in ("SELECT ", "INSERT INTO ", "UPDATE ", "DELETE FROM ")
            if statement in text
        )
    assert offenders == []


def test_a_gateway_reads_upserts_and_deletes_behind_the_version_guard() -> None:
    store = LiveStore.in_memory(app_version=APP_VERSION)
    table = PagesTable(store.connection)
    try:
        created = ("page-1", "asset-1", "sha-1", 1, 0, "", "new", 1)
        assert table.select("page-1") is None
        assert table.current_version("page-1") is None
        assert table.upsert(created, base=None) is True
        assert table.current_version("page-1") == 1
        row = table.select("page-1")
        assert row is not None
        assert row["status"] == "new"

        moved = ("page-1", "asset-1", "sha-1", 2, 90, "photo", "read", 2)
        assert table.upsert(moved, base=99) is False
        assert table.current_version("page-1") == 1
        assert table.upsert(moved, base=1) is True
        assert table.current_version("page-1") == 2

        table.delete("page-1")
        assert table.select("page-1") is None
    finally:
        store.close()


def test_a_gateway_owns_its_tables_named_queries() -> None:
    store = LiveStore.in_memory(app_version=APP_VERSION)
    table = JobsTable(store.connection)
    try:
        table.replace(("job-1", "read", "page", "batch-1/page-1", "running", 1, "", "", "", 1, "now"))
        table.replace(("job-2", "read", "page", "batch-1/page-2", "running", 1, "", "", "", 2, "now"))
        latest = table.latest("page", "batch-1/page-1")
        assert latest is not None
        assert latest["job_id"] == "job-1"
        assert tuple(row["job_id"] for row in table.latest_for_batch("batch-1")) == ("job-1", "job-2")
        assert tuple(row["job_id"] for row in table.running()) == ("job-1", "job-2")
    finally:
        store.close()


def test_a_gateway_refuses_an_undeclared_identifier() -> None:
    store = LiveStore.in_memory(app_version=APP_VERSION)
    table = PagesTable(store.connection)
    try:
        with pytest.raises(ValueError, match="no declared column"):
            table.delete_where("not_a_column", "x")
        with pytest.raises(ValueError, match="no version column"):
            ContentTable(store.connection).current_version("sha-1")
    finally:
        store.close()
