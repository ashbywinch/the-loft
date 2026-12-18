"""The B7-ii read flip — rebuild and prove parity, back up, flip, publish, freeze.

The operator order is `docs/PLAN/rewrite-flip-runbook.md`: every precondition
runs before the env flag changes, so a parity gap or failed backup leaves the
file archive as the live read source. After the flag is written, the
projection is published from the live database and the old-shape archive tree
is made read-only as the rollback snapshot. Restarting the supervised server
and worker and walking the app are the operator's remaining manual steps.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from loft.archive.archive import Archive
from loft.archive.export.archive_view import ArchiveView
from loft.archive.operational import NightlyJob, write_continuity
from loft.archive.projection import DeriveError, Projection
from loft.archive.verify import Gates
from loft.cli.environment_file import EnvironmentFile
from loft.cli.parity import check_parity
from loft.live.build import app_version
from loft.live.errors import LiveError
from loft.live.file_store import DiskStore
from loft.live.schema import SchemaError
from loft.live.store import LiveStore
from loft.records.loft_paths import LoftPaths


class ReadCutover:
    """The one-command local B7-ii flip over a live database and its archive."""

    def __init__(
        self,
        *,
        database: Path,
        data_dir: Path,
        env_file: Path,
        paths: LoftPaths,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.archive_dir: Path = paths.archive_dir
        self.database: Path = Path(database)
        self.data_dir: Path = Path(data_dir)
        self.env_file: EnvironmentFile = EnvironmentFile(Path(env_file))
        self.paths: LoftPaths = paths
        self._now: Callable[[], datetime] = now or (lambda: datetime.now(UTC))

    def run(self) -> int:
        """Run the flip in order; return 0 only when every step passed."""
        if not self.database.is_file():
            print(f"cutover: no live database at {self.database} — run migrate first")
            return 1
        if not self.archive_dir.is_dir():
            print(f"cutover: no archive tree at {self.archive_dir}")
            return 1
        if not self.env_file.path.is_file():
            print(f"cutover: no env file at {self.env_file.path}")
            return 1
        try:
            store = LiveStore.open(self.database, app_version=app_version())
        except SchemaError as error:
            print(f"cutover: {error}")
            return 1
        try:
            return self._flip(store)
        except (LiveError, SchemaError, DeriveError, OSError) as error:
            print(f"cutover: {error}")
            return 1
        finally:
            store.close()

    def _flip(self, store: LiveStore) -> int:
        schema_findings = store.database.verify_schema()
        if schema_findings:
            for finding in schema_findings:
                print(f"cutover: schema: {finding}")
            print("cutover: refused — the schema does not verify")
            return 1
        print(f"cutover: schema ok: {self.database}")

        store.rebuild_all()
        print("cutover: rebuilt the live projections from the event log")

        chain_findings = store.verify_chain()
        gate_findings = Gates(store).findings()
        if chain_findings or gate_findings:
            for finding in (*chain_findings, *gate_findings):
                print(f"cutover: verify: {finding}")
            print("cutover: refused — the store's gates do not verify")
            return 1
        print(f"cutover: gates ok: {self.database}")

        archive = Archive(DiskStore(self.archive_dir))
        if check_parity(archive, store):
            return 1

        nightly = NightlyJob(store, self.paths, now=self._now).run()
        print(
            f"cutover: verified backup at {nightly.nightly} "
            f"(content {nightly.content_id[:12]}, through event {nightly.exported_through})"
        )

        source = ArchiveView(store, archive)
        Projection(source, self.data_dir).build()
        _ = write_continuity(self.data_dir, store.connection, now=self._now())
        print(f"cutover: published {self.data_dir} from the live database")

        changed = self.env_file.enable_database_reads()
        action = "set" if changed else "kept"
        print(f"cutover: {action} LOFT_READ_DB=1 in {self.env_file.path}")

        frozen = self._freeze_archive()
        if frozen:
            print(f"cutover: froze {frozen} path(s) read-only in {self.archive_dir}")
        else:
            print(f"cutover: {self.archive_dir} is already read-only")
        print(
            "cutover: complete — restart the server and worker, then walk the app; "
            "rollback unsets LOFT_READ_DB and thaws the archive tree"
        )
        return 0

    def _freeze_archive(self) -> int:
        """Remove write bits from the old-shape archive tree; return changed paths."""
        root = self.archive_dir
        paths = sorted((root, *root.rglob("*")), key=lambda path: len(path.parts), reverse=True)
        changed = 0
        for path in paths:
            if path.is_symlink():
                continue
            mode = path.lstat().st_mode & 0o7777
            if mode & 0o222:
                path.chmod(mode & ~0o222)
                changed += 1
        return changed
