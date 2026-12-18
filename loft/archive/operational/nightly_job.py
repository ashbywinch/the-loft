"""The nightly job: export, back up, verify, retain and report.

The job is content-addressed: the event log, the content shas and the schema
give one identity, and an unchanged identity writes nothing. That is what
keeps a nightly run from looking different just because it happened at a new
time. A changed identity writes a staging archive and backup, verifies both,
publishes them, and only then marks the export verified.

Retention is one nightly (the latest distinct archive) and two monthly
snapshots with distinct content. A month whose first run sees the same archive
as the previous monthly does not create a new monthly.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from loft.archive.export.human_archive import HumanArchive
from loft.archive.operational import retention
from loft.archive.operational.drill_report import DrillReport
from loft.archive.operational.last_verified import LastVerifiedExport
from loft.archive.operational.nightly_error import NightlyError
from loft.archive.operational.nightly_report import NightlyReport
from loft.archive.operational.operational_backup import OperationalBackup
from loft.archive.operational.retention import RetainedBackup
from loft.archive.operational.tree_sync import sync_tree
from loft.live.content_identity import ContentIdentity
from loft.live.store import LiveStore
from loft.records.loft_paths import LoftPaths


@dataclass(frozen=True)
class ManifestSummary:
    """The fields the nightly job reads from a human archive's manifest."""

    content_id: str
    schema: int


@dataclass(frozen=True)
class HumanOutcome:
    """Whether the human archive was published and which files changed."""

    written: bool
    changed: tuple[str, ...]


@dataclass(frozen=True)
class BackupOutcome:
    """The retained nightly and whether this run wrote it."""

    backup: RetainedBackup
    written: bool


def _manifest_summary(path: Path) -> ManifestSummary | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    content_id = str(data.get("content_id") or "")
    schema = data.get("schema")
    if not content_id or not isinstance(schema, int):
        return None
    return ManifestSummary(content_id=content_id, schema=schema)


class NightlyJob:
    """One nightly run over a store and the operator's paths."""

    def __init__(
        self,
        store: LiveStore,
        paths: LoftPaths | None = None,
        *,
        now: Callable[[], datetime] | None = None,
        monthly_keep: int = 2,
    ) -> None:
        self.store: LiveStore = store
        self.paths: LoftPaths = LoftPaths() if paths is None else paths
        self._now: Callable[[], datetime] = now or (lambda: datetime.now(UTC))
        self.monthly_keep: int = monthly_keep

    def run(self) -> NightlyReport:
        """Run the job; an unchanged archive writes no file and creates no backup."""
        now = self._now()
        identity = ContentIdentity.of(self.store.connection)
        staging = self.paths.nightly_staging
        shutil.rmtree(staging, ignore_errors=True)
        staging.mkdir(parents=True, exist_ok=True)
        try:
            human = self._human(identity, staging)
            backup = self._backup(identity, staging, now)
            monthly = self._monthly(identity, backup.backup, now)
            self._mark(now, identity)
            nightly_root = self.paths.backup_dir / "nightly"
            monthly_root = self.paths.backup_dir / "monthly"
            report = NightlyReport(
                content_id=identity.content_id,
                exported_through=identity.exported_through,
                human_written=human.written,
                human_changed=human.changed,
                backup_written=backup.written,
                nightly=backup.backup.path,
                monthly=monthly,
                retained_nightly=tuple(retained.path for retained in retention.backups(nightly_root)),
                retained_monthly=tuple(retained.path for retained in retention.backups(monthly_root)),
                last_verified_export_at=now.isoformat(),
            )
        except BaseException:
            # leave the staging tree for inspection; the next run clears it
            raise
        else:
            shutil.rmtree(staging, ignore_errors=True)
        return report

    def drill(self) -> DrillReport:
        """Restore the newest and oldest retained dump and check each alone."""
        roots = (self.paths.backup_dir / "nightly", self.paths.backup_dir / "monthly")
        retained = [backup for root in roots for backup in retention.backups(root)]
        if not retained:
            raise NightlyError("no retained backup to drill")
        ordered = sorted(retained, key=lambda backup: (backup.exported_through, backup.label))
        targets = [ordered[-1], ordered[0]]
        restored: list[Path] = []
        findings: list[str] = []
        seen: set[Path] = set()
        for target in targets:
            if target.path in seen:
                continue
            seen.add(target.path)
            restored.append(target.path)
            check = OperationalBackup(self.store, target.path).verify_standalone()
            findings.extend(f"{target.path}: {finding}" for finding in check.findings)
        return DrillReport(restored=tuple(restored), findings=tuple(findings))

    # -- the stages --------------------------------------------------------

    def _human(self, identity: ContentIdentity, staging: Path) -> HumanOutcome:
        """Publish the human archive, or leave an unchanged one untouched."""
        live = self.paths.human_archive_dir
        manifest = _manifest_summary(live / "manifest.json")
        if (
            manifest is not None
            and manifest.content_id == identity.content_id
            and manifest.schema == HumanArchive.SCHEMA
            and HumanArchive(self.store, live).verify().ok
        ):
            return HumanOutcome(written=False, changed=())
        stage = staging / "human"
        archive = HumanArchive(self.store, stage)
        _ = archive.write()
        check = archive.verify()
        if not check.ok:
            raise NightlyError("the human archive did not verify: " + "; ".join(check.findings))
        report = sync_tree(stage, live)
        live_check = HumanArchive(self.store, live).verify()
        if not live_check.ok:
            raise NightlyError("the published human archive did not verify: " + "; ".join(live_check.findings))
        return HumanOutcome(written=True, changed=report.written)

    def _backup(self, identity: ContentIdentity, staging: Path, now: datetime) -> BackupOutcome:
        """Publish a night's backup, or keep the latest when it is the same."""
        root = self.paths.backup_dir / "nightly"
        current = retention.latest(root)
        if (
            current is not None
            and current.content_id == identity.content_id
            and OperationalBackup(self.store, current.path).verify().ok
        ):
            return BackupOutcome(backup=current, written=False)
        stage = staging / "backup"
        backup = OperationalBackup(self.store, stage)
        _ = backup.write()
        check = backup.verify()
        if not check.ok:
            raise NightlyError("the backup did not verify: " + "; ".join(check.findings))
        target = root / now.date().isoformat()
        if target.exists():
            shutil.rmtree(target)
        root.mkdir(parents=True, exist_ok=True)
        if os.stat(stage).st_dev == os.stat(root).st_dev:
            os.replace(stage, target)
        else:
            # a configured staging area on another filesystem cannot rename;
            # copy to a temp sibling in the target root, then rename atomically
            temporary = root / f".{target.name}.{os.urandom(4).hex()}.tmp"
            try:
                shutil.copytree(stage, temporary)
                os.replace(temporary, target)
            except BaseException:
                shutil.rmtree(temporary, ignore_errors=True)
                raise
            shutil.rmtree(stage, ignore_errors=True)
        current = retention.latest(root)
        if current is None:
            raise NightlyError("the new nightly backup is not readable")
        retention.prune_nightly(root, current.path)
        return BackupOutcome(backup=current, written=True)

    def _monthly(self, identity: ContentIdentity, nightly: RetainedBackup, now: datetime) -> Path | None:
        """Promote the night to the month's snapshot when it is new content."""
        root = self.paths.backup_dir / "monthly"
        label = now.strftime("%Y-%m")
        target = root / label
        if target.exists() and not (target / "db-manifest.json").is_file():
            shutil.rmtree(target)
        if target.is_dir():
            retention.prune_monthly(root, keep=self.monthly_keep)
            return target
        last = retention.latest(root)
        if last is not None and last.content_id == identity.content_id:
            retention.prune_monthly(root, keep=self.monthly_keep)
            return None
        promoted = retention.promote_monthly(nightly.path, root, label)
        retention.prune_monthly(root, keep=self.monthly_keep)
        return promoted

    def _mark(self, now: datetime, identity: ContentIdentity) -> None:
        """Record the verified point only after both artifacts passed."""
        with self.store.lock:
            self.store.connection.execute("BEGIN IMMEDIATE")
            try:
                _ = LastVerifiedExport.write(
                    self.store.connection,
                    exported_through=identity.exported_through,
                    at=now.isoformat(),
                )
                self.store.connection.execute("COMMIT")
            except BaseException:
                self.store.connection.execute("ROLLBACK")
                raise
