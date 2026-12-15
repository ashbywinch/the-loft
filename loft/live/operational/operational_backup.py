"""OperationalBackup."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, ClassVar

from document.date_form import PRECISIONS
from loft.live.content_identity import ContentIdentity
from loft.live.database import LiveDatabase
from loft.live.operational.backup_error import BackupError
from loft.live.operational.backup_report import BackupReport
from loft.live.operational.backup_verification import BackupVerification
from loft.live.path_overlap import paths_overlap
from loft.live.schema import Schema
from loft.live.store import LiveStore
from loft.live.tables import AssetsTable, ContentTable, EventsTable, SchemaMigrationsTable, SearchTable, Tables
from loft.live.verify import Projections
from tools.loft_paths import LoftPaths
from tools.records import (
    EVENT_KINDS,
    ITEM_STATUSES,
    ITEM_TYPES,
    RECORD_STATUSES,
    RELATIONSHIP_KINDS,
    TRANSCRIPTION_STATUSES,
)


class OperationalBackup:
    """The operational backup and its restore check."""

    LIVE_ROOTS: ClassVar[tuple[Path, ...]] = (
        LoftPaths.ARCHIVE_DIR,
        LoftPaths.WORKSPACE / "archive",
        LoftPaths.WORKSPACE / "backup",
        LoftPaths.HUMAN_ARCHIVE_DIR,
    )
    CONTRACT_TABLES: ClassVar[tuple[str, ...]] = (
        "events",
        "content",
        "items",
        "item_refs",
        "item_assets",
        "item_content",
        "people",
        "person_residences",
        "places",
        "orgs",
        "themes",
        "theme_items",
        "relationships",
        "documents",
        "document_pages",
        "batches",
        "scans",
        "pages",
        "page_rows",
        "page_row_links",
        "row_checks",
        "row_adjustments",
        "readings",
        "review_sessions",
        "claims",
        "review_messages",
        "review_decisions",
        "assets",
        "aliases",
        "withdrawals",
        "commands",
        "accounts",
    )
    SCHEMA_FILE = "migrations/0001.sql"

    def __init__(self, store: LiveStore, out: Path) -> None:
        self.store: LiveStore = store
        self.out: Path = out

    def write(self) -> BackupReport:
        """Write the operational backup to the scratch path.

        The database is copied to an in-memory snapshot under the writer's
        lock, then the files are written from that snapshot with the lock
        released — the dump, the content, the events and the manifest are one
        consistent snapshot, and a file write never holds the write lock."""
        self._check_out()
        self.out.mkdir(parents=True, exist_ok=True)
        # the index is regenerable and not part of the dump, but refreshing it
        # keeps the source snapshot's search projection current for the
        # restored comparison (and costs one short transaction)
        self.store.search.refresh()
        snapshot = sqlite3.connect(":memory:")
        snapshot.row_factory = sqlite3.Row
        try:
            with self.store.lock:
                self.store.connection.backup(snapshot)
            return self._write_snapshot(snapshot)
        finally:
            snapshot.close()

    def _write_snapshot(self, connection: sqlite3.Connection) -> BackupReport:
        self._write_dump(connection)
        self._write_content(connection)
        self._write_events(connection)
        self._write_catalogs(connection)
        self._write_schema(connection)
        self._write_vocabulary()
        self._write_readme()
        counts = {table: _row_count(connection, table) for table in self.CONTRACT_TABLES}
        identity = ContentIdentity.of(connection)
        self._write_manifest(connection, counts, identity)
        return BackupReport(
            out=self.out,
            counts=counts,
            files=len(self._files()),
            exported_through=identity.exported_through,
        )

    def verify(self) -> BackupVerification:
        """Restore the dump into a scratch DB and compare the backup with the
        live source — the nightly job's check that the copy is current."""
        return self._restore(compare_source=True)

    def verify_standalone(self) -> BackupVerification:
        """Restore the dump and check it against its own manifest — the drill's
        check of a retained copy, which may be older than the live source."""
        return self._restore(compare_source=False)

    def _restore(self, *, compare_source: bool) -> BackupVerification:
        """Restore the dump into a scratch DB and check the backup contract."""
        findings: list[str] = []
        manifest_path = self.out / "db-manifest.json"
        if not manifest_path.is_file():
            return BackupVerification(findings=("db-manifest.json is missing",), counts={})
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        listed = manifest.get("files", {})
        actual = {path.relative_to(self.out).as_posix() for path in self.out.rglob("*") if path.is_file()}
        for name, digest in listed.items():
            path = self.out / name
            if not path.is_file():
                findings.append(f"manifest lists a missing file: {name}")
            elif _file_sha(path) != digest:
                findings.append(f"{name} does not match its sha256")
        findings.extend(
            f"file not in db-manifest.json: {name}" for name in sorted(actual - set(listed) - {"db-manifest.json"})
        )
        dump = (self.out / "db.sql").read_text(encoding="utf-8")
        restored = sqlite3.connect(":memory:")
        restored.row_factory = sqlite3.Row
        try:
            restored.executescript(dump)
            integrity = restored.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                findings.append(f"restored database integrity: {integrity}")
            restored_store = LiveStore(LiveDatabase(restored), app_version="verify")
            if compare_source and Projections.digest(restored) != Projections.digest(self.store.connection):
                findings.append("the restored projections differ from the source")
            # the dump omits the FTS index; the restore rebuilds it from the
            # typed rows
            SearchTable(restored).create()
            _ = restored_store.search.rebuild()
            if compare_source and restored_store.search.digest() != self.store.search.digest():
                findings.append("the restored search index differs from the source")
            counts = {table: _row_count(restored, table) for table in self.CONTRACT_TABLES}
            if counts != manifest.get("counts"):
                findings.append("the restored counts differ from the manifest")
            if _heads(restored) != manifest.get("heads"):
                findings.append("the restored event heads differ from the manifest")
            findings.extend(restored_store.verify_chain())
            findings.extend(self._verify_content(restored))
        finally:
            restored.close()
        return BackupVerification(findings=tuple(findings), counts=counts)

    # -- writes ------------------------------------------------------------

    def _check_out(self) -> None:
        out = self.out.resolve()
        for root in self.LIVE_ROOTS:
            live = root.resolve()
            if paths_overlap(out, live):
                raise BackupError(f"refusing to write the backup inside the live tree: {out}")
        if out.exists() and any(out.iterdir()):
            raise BackupError(f"{out} is not an empty scratch directory")

    def _write_dump(self, connection: sqlite3.Connection) -> None:
        dump = "\n".join(connection.iterdump())
        (self.out / "db.sql").write_text(_without_search(dump) + "\n", encoding="utf-8")

    def _write_content(self, connection: sqlite3.Connection) -> None:
        for row in ContentTable(connection).all_by_sha():
            data = bytes(row["bytes"]) if row["bytes"] is not None else Path(row["path"]).read_bytes()
            directory = self.out / "content" / row["sha256"][:2]
            directory.mkdir(parents=True, exist_ok=True)
            (directory / row["sha256"]).write_bytes(data)

    def _write_events(self, connection: sqlite3.Connection) -> None:
        by_year: dict[str, list[dict[str, Any]]] = {}
        for row in EventsTable(connection).all_by_seq():
            event = dict(row)
            by_year.setdefault(str(event["recorded_at"])[:4], []).append(event)
        directory = self.out / "events"
        directory.mkdir(parents=True, exist_ok=True)
        for year, events in sorted(by_year.items()):
            lines = [json.dumps(event, sort_keys=True, default=str) for event in events]
            (directory / f"events-{year}.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _write_catalogs(self, connection: sqlite3.Connection) -> None:
        content = [
            {key: row[key] for key in ("sha256", "mime", "size", "created_at")}
            for row in ContentTable(connection).all_by_sha()
        ]
        self._write_json("content.json", content)
        assets = [dict(row) for row in AssetsTable(connection).all_by_id()]
        self._write_json("assets.json", assets)

    def _write_schema(self, connection: sqlite3.Connection) -> None:
        (self.out / "schema").mkdir(parents=True, exist_ok=True)
        truth = Schema.TRUTH.read_text(encoding="utf-8")
        projections = Schema.PROJECTIONS.read_text(encoding="utf-8")
        (self.out / "schema" / "truth.sql").write_text(truth, encoding="utf-8")
        (self.out / "schema" / "projections.sql").write_text(projections, encoding="utf-8")
        migrations = [dict(row) for row in SchemaMigrationsTable(connection).all_by_version()]
        self._write_json("migrations.json", migrations)
        (self.out / "migrations").mkdir(parents=True, exist_ok=True)
        (self.out / self.SCHEMA_FILE).write_text(truth + "\n" + projections, encoding="utf-8")

    def _write_vocabulary(self) -> None:
        self._write_json(
            "vocabulary.json",
            # lucidlint: ignore record-shape the _write_vocabulary row wire; the keys are the table's columns
            {
                "item_types": sorted(ITEM_TYPES),
                "event_kinds": sorted(EVENT_KINDS),
                "item_statuses": sorted(ITEM_STATUSES),
                "record_statuses": sorted(RECORD_STATUSES),
                "relationship_kinds": sorted(RELATIONSHIP_KINDS),
                "date_precisions": sorted(PRECISIONS),
                "transcription_statuses": sorted(TRANSCRIPTION_STATUSES),
            },
        )
        (self.out / "payload-schemas").mkdir(parents=True, exist_ok=True)
        (self.out / "payload-schemas" / "README.md").write_text(
            "# Payload schemas\n\n"
            "The event payloads are the domain classes' wire forms, `payload_schema` 1:\n"
            "`Person`, `Place`, `Org`, `Theme` and `Relationship` (`tools/records.py`,\n"
            "`tools/theme.py`); the item sidecar plus its content shas and asset catalog\n"
            "(`loft/live/items.py`); the review session's attempts (`loft/live/review_row.py`);\n"
            "and the pipeline's batch/page/document states (`loft/live/batch_row.py`,\n"
            "`page_row.py`, `document_row.py`). The schema source is in `schema/`.\n",
            encoding="utf-8",
        )

    def _write_readme(self) -> None:
        (self.out / "README.md").write_text(
            "# The Loft — the operational backup\n\n"
            "This is the full system: the SQL dump, the content store, the event log, the\n"
            "schema and the manifests. It restores the DB; the human archive is a publication,\n"
            "not this backup.\n\n"
            "## Restore\n\n"
            "1. `sqlite3 restored.db < db.sql` — the dump is complete; the pragmas are the\n"
            "   connection's (`schema/truth.sql`).\n"
            "2. `content/` mirrors the content store; the dump carries the inline bytes. A\n"
            "   path-backed blob is re-hashed against its filename.\n"
            "3. `events/` is the audit log; `schema/` and `migrations/` are the DDL and the\n"
            "   migration records; `vocabulary.json` and `payload-schemas/` describe the\n"
            "   payloads.\n"
            "4. `PRAGMA integrity_check`; then `loft rebuild` and compare the projections.\n\n"
            "## Verify\n\n"
            "`db-manifest.json` records `exported_through`, every contract table's count, each\n"
            "entity's head hash and every file's sha256. `loft backup --verify` restores the\n"
            "dump into a scratch DB and compares the projections and the counts.\n",
            encoding="utf-8",
        )

    def _write_manifest(
        self, connection: sqlite3.Connection, counts: dict[str, int], identity: ContentIdentity
    ) -> None:
        heads: dict[str, str] = {
            f"{row['entity_kind']}/{row['entity_id']}": row["hash"] for row in EventsTable(connection).hash_rows()
        }
        files = {
            path.relative_to(self.out).as_posix(): _file_sha(path)
            for path in self.out.rglob("*")
            if path.is_file() and path.name != "db-manifest.json"
        }
        self._write_json(
            "db-manifest.json",
            # lucidlint: ignore record-shape the _write_manifest row wire; the keys are the table's columns
            {
                "schema": 1,
                "exported_through": identity.exported_through,
                "exported_at": identity.last_event_at,
                "content_id": identity.content_id,
                "counts": counts,
                "heads": heads,
                "files": files,
            },
        )

    # -- helpers -----------------------------------------------------------

    def row_count(self, table: str) -> int:
        return _row_count(self.store.connection, table)

    def _files(self) -> list[Path]:
        return [path for path in self.out.rglob("*") if path.is_file()]

    def _write_json(self, name: str, data: Any) -> None:
        path = self.out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, sort_keys=True, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    def _verify_content(self, restored: sqlite3.Connection) -> list[str]:
        findings: list[str] = []
        catalog = json.loads((self.out / "content.json").read_text(encoding="utf-8"))
        if len(catalog) != _row_count(restored, "content"):
            findings.append("content.json does not cover the restored content rows")
        for row in catalog:
            path = self.out / "content" / row["sha256"][:2] / row["sha256"]
            if not path.is_file():
                findings.append(f"content file {row['sha256']} is missing")
            elif _file_sha(path) != row["sha256"]:
                findings.append(f"content file {row['sha256']} does not match its sha")
            stored = ContentTable(restored).select(row["sha256"])
            if (
                stored is not None
                and stored["bytes"] is not None
                and hashlib.sha256(bytes(stored["bytes"])).hexdigest() != row["sha256"]
            ):
                findings.append(f"restored content {row['sha256']} does not match its bytes")
        return findings


def _file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _heads(connection: sqlite3.Connection) -> dict[str, str]:
    return {f"{row['entity_kind']}/{row['entity_id']}": row["hash"] for row in EventsTable(connection).hash_rows()}


def _is_search_statement(statement: str) -> bool:
    """Whether the dump statement belongs to the FTS index or its shadow
    tables. The index is regenerable, so the backup never carries it
    (TECHSPEC/07 §18.8); the restore rebuilds it from the typed rows.
    `search_docs` is a typed projection row and stays."""
    if statement.startswith(("CREATE TABLE search_docs", 'INSERT INTO "search_docs"', 'DELETE FROM "search_docs"')):
        return False
    search_object = re.compile(
        r"\b(?:CREATE(?:\s+VIRTUAL)?\s+TABLE|INSERT INTO|DELETE FROM|DROP TABLE)\s+[\"']?"
        r"search(?:_(?:config|content|data|docsize|idx))?[\"']?\b"
    )
    if search_object.search(statement):
        return True
    if statement.startswith("INSERT INTO sqlite_master"):
        virtual = re.compile(r"CREATE VIRTUAL TABLE\s+[\"']?search[\"']?\b")
        return virtual.search(statement) is not None
    return False


def _dump_statements(dump: str) -> list[str]:
    """The dump's whole SQL statements — `complete_statement` keeps a table's
    multi-line `CREATE VIRTUAL TABLE` text in one piece."""
    statements: list[str] = []
    buffered = ""
    for line in dump.splitlines(keepends=True):
        buffered += line
        if sqlite3.complete_statement(buffered):
            statements.append(buffered.strip())
            buffered = ""
    if buffered.strip():
        statements.append(buffered.strip())
    return statements


def _without_search(dump: str) -> str:
    """The dump minus the regenerable FTS table and its shadow tables."""
    return "\n".join(statement for statement in _dump_statements(dump) if not _is_search_statement(statement))


def _row_count(connection: sqlite3.Connection, table: str) -> int:
    return Tables.by_name(table)(connection).count()
