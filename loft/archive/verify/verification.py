"""Verification."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

from loft.archive.archive import Archive
from loft.archive.verify.identity_sources import IdentitySources
from loft.archive.verify.projections import Projections
from loft.archive.verify.verification_report import VerificationReport
from loft.live import tables as gateways
from loft.live.batch_row import page_id_of
from loft.live.file_store import DiskStore
from loft.live.registry import list_batches
from loft.live.store import LiveStore
from loft.records.loft_paths import LoftPaths
from loft.records.records import ImportsTable, OrgsTable, PeopleTable, PlacesTable, ThemesTable


class Verification:
    """The gate's checks, over one store and the archive/workspace sources."""

    def __init__(self, store: LiveStore, *, archive_dir: Path, workspace: Path) -> None:
        self.store: LiveStore = store
        self.archive: Archive = Archive(DiskStore(archive_dir))
        self.archive_dir: Path = archive_dir
        self.workspace: Path = workspace
        self.findings: list[str] = []

    def findings_for(
        self,
        *,
        dry_operations: tuple[str, ...],
        executed_operations: tuple[str, ...],
        tree_before: str,
        tree_after: str,
    ) -> VerificationReport:
        self._operations(dry_operations, executed_operations)
        self._counts()
        self._versions()
        self._bytes()
        self._sample()
        self._tree(tree_before, tree_after)
        before = Projections.digest(self.store.connection)
        search_before = self.store.search.digest()
        self.store.rebuild_all()
        after = Projections.digest(self.store.connection)
        if before != after:
            self.findings.append("rebuild equality: the projections changed after replaying the event log")
        if self.store.search.digest() != search_before:
            self.findings.append("rebuild equality: the search index changed after replaying the event log")
        if self.store.verify_chain() != ():
            self.findings.extend(self.store.verify_chain())
        return VerificationReport(
            findings=tuple(self.findings),
            counts=self._store_counts(),
            digest_before=before,
            digest_after=after,
        )

    def _operations(self, dry: tuple[str, ...], executed: tuple[str, ...]) -> None:
        if dry != executed:
            self.findings.append(
                f"dry-run operations ({len(dry)}) differ from the executed operations ({len(executed)})"
            )

    def _tree(self, before: str, after: str) -> None:
        if before != after:
            self.findings.append("the old tree changed during the migration (it must be read-only)")

    def _counts(self) -> None:
        expected = self._expected_counts()
        actual = self._store_counts()
        for key, count in expected.items():
            if actual.get(key) != count:
                self.findings.append(f"count {key}: store has {actual.get(key)}, archive has {count}")

    def _expected_counts(self) -> dict[str, int]:
        identity = self._identity_tables()
        imports = self._imports_table()
        batches = list_batches(self.workspace / LoftPaths.REGISTRY)
        # lucidlint: ignore record-shape the archive's counts report, keyed by collection name
        return {
            "people": len(identity.people.people),
            "places": len(identity.places.places),
            "orgs": len(identity.orgs.orgs),
            "themes": len(identity.themes.themes),
            "relationships": len(identity.people.relationships),
            "items": len(self.archive.item_ids()),
            "review_sessions": len(imports.imports),
            "review_messages": sum(
                len(attempt.messages) for session in imports.imports for attempt in session.attempts
            ),
            "review_decisions": sum(
                len(attempt.decisions) for session in imports.imports for attempt in session.attempts
            ),
            "batches": len(batches),
            "scans": sum(len(batch.pages) for batch in batches),
            "pages": sum(len(batch.pages) for batch in batches),
            "documents": sum(len(batch.boundaries or []) for batch in batches),
            "document_pages": sum(len(boundary.pages) for batch in batches for boundary in batch.boundaries or []),
        }

    def _store_counts(self) -> dict[str, int]:
        tables = (
            gateways.PeopleTable,
            gateways.PlacesTable,
            gateways.OrgsTable,
            gateways.ThemesTable,
            gateways.RelationshipsTable,
            gateways.ItemsTable,
            gateways.ReviewSessionsTable,
            gateways.ReviewMessagesTable,
            gateways.ReviewDecisionsTable,
            gateways.BatchesTable,
            gateways.ScansTable,
            gateways.PagesTable,
            gateways.DocumentsTable,
            gateways.DocumentPagesTable,
        )
        return {table.TABLE: table(self.store.connection).count() for table in tables}

    def _identity_tables(self) -> IdentitySources:
        def table(name: str, kind: type) -> Any:
            value = self.archive.get_identity(name)
            if value is None:
                raise ValueError(f"the archive has no {name} table")
            if not isinstance(value, kind):
                raise ValueError(f"the archive's {name} table is {type(value).__name__}")
            return value

        return IdentitySources(
            people=table("people", PeopleTable),
            places=table("places", PlacesTable),
            orgs=table("orgs", OrgsTable),
            themes=table("themes", ThemesTable),
        )

    def _imports_table(self) -> ImportsTable:
        value = self.archive.get_identity("imports")
        if value is None:
            return ImportsTable(imports=())
        if not isinstance(value, ImportsTable):
            raise ValueError(f"the archive's imports table is {type(value).__name__}")
        return value

    def _versions(self) -> None:
        for row in gateways.ItemsTable(self.store.connection).versions():
            versions = self.archive.item_versions(row["item_id"])
            if not versions:
                self.findings.append(f"item {row['item_id']} is in the store but not the archive")
            elif int(row["version"]) != max(versions):
                self.findings.append(
                    f"item {row['item_id']} version {row['version']} does not match the archive's {max(versions)}"
                )

    def _bytes(self) -> None:
        for row in gateways.ContentTable(self.store.connection).with_bytes():
            if row["bytes"] is None:
                continue
            if hashlib.sha256(bytes(row["bytes"])).hexdigest() != row["sha256"]:
                self.findings.append(f"content {row['sha256']} does not match its bytes")
        for row in gateways.AssetsTable(self.store.connection).paths():
            path = self.archive_dir / row["path"]
            if not path.is_file():
                self.findings.append(f"asset {row['path']} is missing")
            elif hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                self.findings.append(f"asset {row['path']} does not match its sha")

    def _sample(self) -> None:
        for row in gateways.ItemsTable(self.store.connection).non_deleted_ids(10):
            item = self.store.items.require(row["item_id"])
            old = self.archive.get_item(row["item_id"])
            if old is None:
                self.findings.append(f"sample item {item.id} is not in the archive")
                continue
            if (item.title, item.type, item.date, item.status) != (old.title, old.type, old.date, old.status):
                self.findings.append(f"sample item {item.id} differs from the archive")
        people = self._identity_tables().people
        for person in people.people[:5]:
            if self.store.people.get(person.id) is None:
                self.findings.append(f"sample person {person.id} is missing")
        batches = list_batches(self.workspace / LoftPaths.REGISTRY)
        for batch in batches:
            for index, boundary in enumerate((batch.boundaries or [])[:5]):
                document = self.store.documents.get(f"{batch.batch_id}/doc-{index + 1}")
                if document is None:
                    self.findings.append(f"sample document {batch.batch_id}/doc-{index + 1} is missing")
                    continue
                pages = [page.page_id for page in self.store.documents.pages(document.document_id)]
                if pages != [page_id_of(batch.batch_id, page) for page in boundary.pages]:
                    self.findings.append(f"sample document {document.document_id} pages differ")
