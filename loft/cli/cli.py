"""The loft CLI — the one operator surface for the archive's tools.

``loft publish | serve | capture-memory | gedcom in|out | eval-memory``.
Every command constructs an object-model noun and calls its methods —
Archive.publish(), Server.serve(), Archive.capture_memory(),
GedcomDocument.to_text()/from_text() — so the domain vocabulary lives in
the nouns, and the CLI is a thin argument surface. No per-module __main__
shims (coding-standards.md): a command's argv handling lives here, and
the ``scripts/loft`` wrapper forwards it.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import uvicorn

from loft.app.api.account_mirror import AccountMirror
from loft.app.api.local_service import LocalService, LocalServiceError
from loft.app.api.remote_accounts import RemoteAccounts, RemoteAccountsError
from loft.app.api.remote_outbox import RemoteOutbox, RemoteOutboxError
from loft.app.api.server import Server, ServerConfig, build_app, lan_addresses
from loft.app.api.transcript_mirror import TranscriptMirror
from loft.archive.anchor import Anchor
from loft.archive.archive import Archive
from loft.archive.compat import CompatibilityExport
from loft.archive.compat_items import ItemCompatibility
from loft.archive.compat_pages import WorkExport
from loft.archive.export import ExportError, HumanArchive
from loft.archive.export.archive_view import ArchiveView
from loft.archive.export.r2_store import R2Store
from loft.archive.export.r2_store_error import R2StoreError
from loft.archive.export.release_publisher import ReleasePublisher
from loft.archive.export.remote_release import verify_remote_release_from_env
from loft.archive.export.view_images import ViewImages
from loft.archive.gedcom_document import GedcomDocument
from loft.archive.gedcom_shapes import GedcomShapes
from loft.archive.import_claims import import_claims
from loft.archive.memory import Assessor
from loft.archive.migrate import VerificationInputs, migrate, verify
from loft.archive.operational import (
    BackupError,
    NightlyError,
    NightlyJob,
    OperationalBackup,
    write_continuity,
)
from loft.archive.projection import Projection
from loft.archive.repair_review import RepairError, repair_review
from loft.archive.verify import Gates, Projections, tree_digest
from loft.cli.cutover import ReadCutover
from loft.cli.parity import check_parity
from loft.live.adopt_writes import AdoptWrites
from loft.live.build import Repo, app_version
from loft.live.database import LiveDatabase
from loft.live.errors import LiveError
from loft.live.file_store import DiskStore
from loft.live.job_writes import JobWrites
from loft.live.paths import default_database_path, read_database_enabled
from loft.live.registry import RegistryError, list_batches
from loft.live.schema import SchemaError
from loft.live.store import LiveStore
from loft.live.tables import EventsTable
from loft.pipeline.model.ai_client import AIClient, AIClientError
from loft.pipeline.stage_writes import StageWrites, import_classes
from loft.pipeline.sync import reprocess_page_transcription
from loft.pipeline.sync_agent import SyncAgent
from loft.pipeline.worker import Worker
from loft.records.loft_paths import LoftPaths


def _archive(archive_dir: str) -> Archive:
    return Archive(DiskStore(Path(archive_dir)))


def cmd_publish(args: argparse.Namespace) -> int:
    """Regenerate the projection from the archive, or from the live store when
    the read flag is on (B7) — the flag off is the rollback."""
    archive = _archive(args.archive)
    database = Path(args.db)
    using_db = read_database_enabled() and database.is_file()
    if read_database_enabled() and not database.is_file():
        print(f"publish: no live database at {database} — publishing from the file archive")
    live = LiveStore.open(database, app_version=app_version()) if using_db else None
    try:
        source = ArchiveView(live, archive) if live is not None else archive
        Projection(source, Path(args.data)).build()
        if live is not None:
            _ = write_continuity(Path(args.data), live.connection, now=datetime.now(UTC))
    finally:
        if live is not None:
            live.close()
    origin = "the live database" if using_db else "the file archive"
    print(f"published {args.archive} from {origin} -> {args.data}")
    return 0


def cmd_publish_read_model(args: argparse.Namespace) -> int:
    """Publish the live database as a dated R2 read-model release."""
    path = Path(args.path)
    if not path.is_file():
        print(f"publish-read-model: no live database at {path}")
        return 1
    store: LiveStore | None = None
    try:
        store = LiveStore.open(path, app_version=app_version())
        publisher = ReleasePublisher(
            R2Store.from_env(),
            view_images=ViewImages(
                LoftPaths.WORK_DIR,
                LoftPaths.ARCHIVE_DIR,
                allowed_roots=(LoftPaths.USER_SCAN_AREA,),
            ),
        )
        report = publisher.publish(
            store,
            release=args.release or None,
            verify=verify_remote_release_from_env,
        )
    except (LiveError, R2StoreError) as error:
        print(f"publish-read-model: {error}")
        return 1
    finally:
        if store is not None:
            store.close()
    print(
        f"read model: published release {report.release} "
        f"({report.uploaded} uploaded, {report.reused} reused, {report.deleted} old deleted; "
        f"media {report.media_uploaded} uploaded, {report.media_reused} reused, {report.media_bytes} bytes)"
    )
    return 0


def _capture_client() -> AIClient | None:
    """The capture client when an API key exists — the capture API needs the
    key; absent, the server serves without capture (visible, never silent)."""
    try:
        return AIClient(max_tokens=Assessor.ASSESS_MAX_TOKENS)
    except AIClientError as e:
        print(f"serve: no capture client ({e}) — serving the app only")
        return None


def _command(
    sub: Any,
    name: str,
    help_text: str,
    fn: Callable[[argparse.Namespace], int],
    **defaults: Any,
) -> argparse.ArgumentParser:
    """A subcommand that dispatches straight to one handler — every loft
    command follows the same registration shape: a parser on *sub*, wired
    to *fn* as the dispatcher, then the command's own arguments."""
    p = sub.add_parser(name, help=help_text)
    p.set_defaults(fn=fn, **defaults)
    return p


def _live_store(path: str, *, purpose: str = "serve") -> LiveStore | None:
    """The live database the surface writes through, or None.

    Without a database the surface keeps the file path (the rollback) and says
    so, never silently serving a half-flipped surface."""
    database = Path(path)
    if not database.is_file():
        print(f"{purpose}: no live database at {database} — the file path only (run migrate to flip)")
        return None
    return LiveStore.open(database, app_version=app_version())


def serve_app(_env: Mapping[str, str] | None = None) -> Any:
    """The uvicorn factory for --reload (make serve always auto-reloads
    the backend on source changes). The reloader re-imports
    this module and calls the factory fresh in a subprocess — the server's
    configuration travels via the environment the CLI set before running.
    ``_env`` is the injectable seam for tests; None reads the process env."""
    env = os.environ if _env is None else _env
    client = _capture_client()
    return build_app(
        ServerConfig(
            DiskStore(Path(env["LOFT_ARCHIVE"])),
            Path(env["LOFT_DATA"]),
            client,
            Path(env["LOFT_APP"]),
            live=_live_store(env.get("LOFT_DB", str(default_database_path()))),
        ),
        _env=env,
    )


def cmd_serve(args: argparse.Namespace) -> int:
    if args.reload:
        # auto-reload: uvicorn needs the app as an import string + factory —
        # the config rides the environment into the reloader's subprocess
        os.environ["LOFT_ARCHIVE"] = str(args.archive)
        os.environ["LOFT_DATA"] = str(args.data)
        os.environ["LOFT_APP"] = str(args.app)
        os.environ["LOFT_DB"] = str(args.db)
        if args.host == "0.0.0.0":
            for addr in lan_addresses():
                print(f"Serving {args.app} at http://{addr}:{args.port} (no-cache, reload on)")
        else:
            print(f"Serving {args.app} on {args.host}:{args.port} (no-cache, reload on)")
        uvicorn.run(
            "loft.cli.cli:serve_app",
            factory=True,
            reload=True,
            # Watch only the backend source — the whole-repo watch scans and
            # reloads on .venv/conda-tools churn, and uvicorn's reload-exclude
            # patterns can't match mid-path dirs (Path.match is right-aligned;
            # absolute patterns are rejected outright). Narrow roots are the
            # honest fix: loft/ is the backend (editing a test must not bounce
            # the server, and a pipeline edit must reload it); the frontend is
            # served without a build step.
            reload_dirs=[str(Repo.ROOT / "loft")],
            host=args.host,
            port=args.port,
            log_level="info",
        )
        return 0

    client = _capture_client()
    Server(
        ServerConfig(
            DiskStore(Path(args.archive)),
            Path(args.data),
            client,
            Path(args.app),
            live=_live_store(args.db),
        ),
        host=args.host,
        port=args.port,
    ).serve()
    return 0


def cmd_capture_memory(args: argparse.Namespace) -> int:
    account = sys.stdin.read() if args.account == "-" else Path(args.account).read_text(encoding="utf-8")
    try:
        client = AIClient(max_tokens=Assessor.ASSESS_MAX_TOKENS)
    except AIClientError as e:
        print(f"capture-memory: no API key: {e}")
        return 1
    story = _archive(args.archive).capture_memory(
        client,
        anchor=Anchor.from_dict(json.loads(args.anchor)) if args.anchor else Anchor(),
        who=args.who,
        account=account,
        status=args.status,
    )
    print(f"saved story {story.id} ({args.status})")
    return 0


class _WorkCommand:
    """The operator's one surface over the worker: requeue, plan, reconcile one
    batch, watch, or one sweep — the paths and the worker travel together."""

    def __init__(self, paths: LoftPaths, worker: Worker) -> None:
        self.paths: LoftPaths = paths
        self.worker: Worker = worker

    def requeue(self, batch_id: str) -> int:
        try:
            _ = self.worker.requeue(batch_id)
        except RegistryError as exc:
            print(f"worker: {exc}")
            return 1
        return 0

    def selected(self, batch_id: str) -> list[Any]:
        """The registry records this command is about: all of them, or the one."""
        return [
            record for record in list_batches(self.paths.registry_dir) if not batch_id or record.batch_id == batch_id
        ]

    def plan(self, batch_id: str) -> int:
        """Print every batch's gap (or one batch's) and run nothing."""
        selected = self.selected(batch_id)
        if batch_id and not selected:
            print(f"worker: no batch {batch_id!r} in the registry")
            return 1
        plans = [self.worker.reconciler.plan_batch(record) for record in selected]
        for plan in plans:
            if plan.stages:
                print(f"{plan.batch_id}: {', '.join(plan.stages)}")
                for reason in plan.reasons:
                    print(f"  {reason}")
        print(f"worker: {sum(1 for plan in plans if plan.stages)} of {len(plans)} batch(es) need work")
        return 0

    def reconcile(self, batch_id: str) -> int:
        """Reconcile one batch: the missed-stage write for one pile."""
        selected = self.selected(batch_id)
        if not selected:
            print(f"worker: no batch {batch_id!r} in the registry")
            return 1
        try:
            plan = self.worker.reconciler.run(selected[0])
        except Exception as exc:  # one batch's failure is the command's failure, reported whole
            print(f"worker: {batch_id} FAILED — {type(exc).__name__}: {exc}")
            return 1
        print(f"worker: {batch_id} — {', '.join(plan.stages) or 'nothing to do'}")
        return 0

    def watch(self, resync: float) -> int:
        try:
            self.worker.watch(resync)
        except KeyboardInterrupt:  # the operator's stop is this command's exit, not a crash
            print("worker: stopped")
            return 0
        return 0

    def sweep(self) -> int:
        report = self.worker.sweep()
        print(
            f"worker: {len(report.adoptions)} pile(s) seen, {len(report.requeued)} requeued, "
            f"{len(report.processed)} batch(es) ran, {len(report.failed)} failed"
        )
        return 1 if report.failed else 0


def _catch_up(live: LiveStore, paths: LoftPaths, writes: AdoptWrites) -> None:
    """Bring the database up to the files: the registry, the classifications
    and today's review queues (the C1 import)."""
    caught_up = writes.sync(paths.registry_dir)
    if caught_up:
        print(f"worker: caught up {len(caught_up)} batch(es) in the live database")
    filled = import_classes(live, paths.work_dir, paths.registry_dir)
    if filled:
        print(f"worker: imported the classification of {len(filled)} batch(es)")
    claims = import_claims(live)
    if claims.opened:
        print(f"worker: opened {len(claims.opened)} review claim(s)")


def cmd_work(
    args: argparse.Namespace,
    *,
    _paths: LoftPaths | None = None,
    _live: LiveStore | None = None,
) -> int:
    """The scan pickup (UR3): requeue when the operator says so, register the
    scan area's piles, and reconcile the machine stages — which stop where a
    person takes over, at the page's row check.

    ``_paths`` and ``_live`` are the test seams: a scratch tree and a store the
    caller already opened, instead of the install's locations and the database
    the argument names."""
    paths = _paths if _paths is not None else LoftPaths(scan_area=Path(args.scan_area))
    live = _live if _live is not None else _live_store(args.db, purpose="work")
    writes = AdoptWrites(live) if live is not None else None
    stages = StageWrites(live, paths.work_dir, paths.registry_dir) if live is not None else None
    jobs = JobWrites(live) if live is not None else None
    command = _WorkCommand(paths, Worker(paths, writes=writes, stages=stages, jobs=jobs))
    if getattr(args, "reread", ""):
        if not args.batch:
            print("work: --reread needs the batch the page belongs to (--batch)")
            return 2
        reprocess_page_transcription(args.batch, args.reread, paths.work_dir, registry_dir=paths.registry_dir)
        print(f"work: re-read {args.batch}/{args.reread}")
        return 0
    if args.plan:
        return command.plan(args.batch)
    if writes is not None and live is not None:
        _catch_up(live, paths, writes)
    if args.requeue:
        return command.requeue(args.requeue)
    if args.batch:
        return command.reconcile(args.batch)
    if args.watch:
        return command.watch(args.watch)
    return command.sweep()


def cmd_db_init(args: argparse.Namespace) -> int:
    """Create the live database from the canonical schema."""
    path = Path(args.path)
    try:
        database = LiveDatabase.create(path, app_version=app_version())
    except SchemaError as error:
        print(f"db init: {error}")
        return 1
    database.close()
    print(f"created {path}")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    """Drain the remote outbox through the local service's write seam."""
    try:
        outbox = RemoteOutbox.from_env()
        if outbox is None:
            print(
                "sync: the remote outbox is not configured — set THE_LOFT_REMOTE_URL and THE_LOFT_WORKER_SERVICE_TOKEN"
            )
            return 1
        env = dict(os.environ)
        if args.service_url:
            env["THE_LOFT_SERVICE_URL"] = args.service_url
        service = LocalService.from_env(env)
        report = SyncAgent(outbox, service).drain()
        mirrored = TranscriptMirror(outbox, service).sync()
    except (LocalServiceError, RemoteOutboxError) as error:
        print(f"sync: {error}")
        return 1
    print(f"sync: applied {report.applied}, parked {report.parked}, rejected {report.rejected} command(s)")
    print(f"sync: mirrored {mirrored} message(s)")
    return 0


def cmd_account(args: argparse.Namespace) -> int:
    """The LAN accounts mirror: invite an email for a person, link a person,
    disable or enable an account, list the accounts."""
    path = Path(args.path)
    if not path.is_file():
        print(f"account: no live database at {path} — run `loft migrate` or `loft db init` first")
        return 1
    try:
        store = LiveStore.open(path, app_version=app_version())
    except SchemaError as error:
        print(f"account: {error}")
        return 1
    try:
        mirror = AccountMirror(store, RemoteAccounts.from_env())
        action = args.account_action
        if action == "invite":
            account = mirror.invite(
                args.email,
                args.person,
                role=args.role,
                account_id=args.account_id or None,
            )
            print(f"account: invited {account.email} as {account.role} for {account.person_id} ({account.account_id})")
        elif action == "link":
            account = mirror.link(args.account_id, args.person)
            print(f"account: linked {account.email} to {account.person_id}")
        elif action == "disable":
            account = mirror.disable(args.account_id)
            print(f"account: disabled {account.email} ({account.account_id})")
        elif action == "enable":
            account = mirror.enable(args.account_id)
            print(f"account: enabled {account.email} ({account.account_id})")
        elif action == "sync":
            accounts = mirror.sync()
            print(f"account: synced {len(accounts)} remote account(s)")
        else:
            for account in store.accounts.all():
                state = "disabled" if account.disabled_at else "active"
                print(f"{account.account_id}\t{account.email}\t{account.person_id}\t{account.role}\t{state}")
    except (LiveError, RemoteAccountsError) as error:
        print(f"account: {error}")
        return 1
    finally:
        store.close()
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Verify the live database: its schema, or the store's validity gates."""
    if args.gates:
        return _verify_gates(Path(args.path))
    if not args.schema:
        print("verify: choose --schema or --gates")
        return 2
    try:
        database = LiveDatabase.open(Path(args.path))
    except SchemaError as error:
        print(f"verify: {error}")
        return 1
    try:
        findings = database.verify_schema()
    finally:
        database.close()
    if findings:
        for finding in findings:
            print(f"verify: {finding}")
        return 1
    print(f"schema ok: {args.path}")
    return 0


def _verify_gates(path: Path) -> int:
    """Run the store's validity gates and print each broken promise."""
    try:
        store = LiveStore.open(path, app_version=app_version())
    except SchemaError as error:
        print(f"verify: {error}")
        return 1
    try:
        findings = Gates(store).findings()
    finally:
        store.close()
    if findings:
        for finding in findings:
            print(f"verify: {finding}")
        return 1
    print(f"gates ok: {path}")
    return 0


def _report_verification(store: LiveStore, run: Any, inputs: VerificationInputs) -> int:
    """Print the A7 gate's findings and verdict; 0 when it passes."""
    report = verify(store, run, inputs)
    for finding in report.findings:
        print(f"verify: {finding}")
    print(
        f"verify: {'ok' if report.ok else 'FAILED'}; rebuild {report.digest_before[:12]} -> {report.digest_after[:12]}"
    )
    return 0 if report.ok else 1


def _migration_store(path: Path, dry_run: bool) -> LiveStore | None:
    """The database the migration writes to; a dry run never creates one."""
    try:
        if path.exists():
            return LiveStore.open(path, app_version=app_version())
        if dry_run:
            print(f"migrate: no database at {path} — run `loft db init` first")
            return None
        return LiveStore.create(path, app_version=app_version())
    except SchemaError as error:
        print(f"migrate: {error}")
        return None


def cmd_migrate(args: argparse.Namespace) -> int:
    """Import the archive and the workspace into the live database."""
    if args.dry_run and args.verify:
        print("migrate: --dry-run and --verify cannot be combined")
        return 2
    path = Path(args.path)
    archive_dir = Path(args.archive)
    workspace = Path(args.workspace)
    store = _migration_store(path, args.dry_run)
    if store is None:
        return 1
    try:
        tree_before = (
            tree_digest((archive_dir, workspace / LoftPaths.REGISTRY, workspace / LoftPaths.WORK))
            if args.verify
            else ""
        )
        dry = (
            migrate(store, archive_dir=archive_dir, workspace=workspace, backup_marker=Path(args.marker), dry_run=True)
            if args.verify
            else None
        )
        run = migrate(
            store,
            archive_dir=archive_dir,
            workspace=workspace,
            backup_marker=Path(args.marker),
            dry_run=args.dry_run,
        )
        if args.dry_run:
            for operation in run.operations:
                print(operation)
            print(f"migrate: {len(run.operations)} operation(s) — dry run, nothing written")
            return 0
        for key, value in sorted(run.counts.items()):
            print(f"{key}: {value}")
        for mismatch in run.mismatches:
            print(f"migrate: {mismatch}")
        if dry is not None:
            verdict = _report_verification(
                store,
                run,
                VerificationInputs(
                    archive_dir=archive_dir,
                    workspace=workspace,
                    dry_operations=dry.operations,
                    tree_before=tree_before,
                ),
            )
            if verdict:
                return verdict
        print(f"migrate: {len(run.operations)} operation(s) applied")
        return 1 if run.mismatches else 0
    finally:
        store.close()


def cmd_rebuild(args: argparse.Namespace) -> int:
    """Drop every projection, replay the event log, and compare the result."""
    path = Path(args.path)
    try:
        store = LiveStore.open(path, app_version=app_version())
    except SchemaError as error:
        print(f"rebuild: {error}")
        return 1
    try:
        before = Projections.digest(store.connection)
        store.rebuild_all()
        after = Projections.digest(store.connection)
        print(f"rebuild: {before} -> {after}")
        if before != after:
            print("rebuild: the projections changed — the rebuild is not equal")
            return 1
        print("rebuild: ok")
        return 0
    finally:
        store.close()


def cmd_withdraw(args: argparse.Namespace) -> int:
    """Withdraw one change or one build: compensate it with later events and mark it."""
    try:
        store = LiveStore.open(Path(args.path), app_version=app_version())
    except SchemaError as error:
        print(f"withdraw: {error}")
        return 1
    try:
        try:
            if args.release is not None:
                withdrawal = store.withdraw_release(
                    args.release, reason=args.reason, actor=args.actor, force=args.force
                )
            else:
                withdrawal = store.withdraw(args.change, reason=args.reason, actor=args.actor, force=args.force)
        except LiveError as error:
            print(f"withdraw: {error}")
            return 1
        print(
            f"withdraw: {withdrawal.withdrawal_id} compensates {withdrawal.target_ref} "
            f"in change {withdrawal.compensation_change_id}"
        )
        for finding in withdrawal.needs_attention:
            print(f"withdraw: needs attention: {finding}")
        if not read_database_enabled():
            archive = _archive(args.archive)
            tables = CompatibilityExport(store, archive).write()
            items = ItemCompatibility(store, archive).write_all()
            work = WorkExport(
                store,
                Path(args.work),
                Path(args.registry),
                events=EventsTable(store.connection),
            ).write(change_id=args.change, release=args.release)
            print(
                f"withdraw: rewrote {', '.join(tables) or 'no identity table'}; "
                f"{len(items)} item(s); {len(work)} work file(s)"
            )
        return 0
    finally:
        store.close()


def cmd_nightly(args: argparse.Namespace) -> int:
    """Run the nightly export, backup, retention and marker."""
    try:
        store = LiveStore.open(Path(args.path), app_version=app_version())
    except SchemaError as error:
        print(f"nightly: {error}")
        return 1
    try:
        paths = LoftPaths(
            human_archive_dir=Path(args.human),
            backup_dir=Path(args.backup),
            nightly_staging=Path(args.staging),
        )
        report = NightlyJob(store, paths, monthly_keep=args.monthly_keep).run()
    except (NightlyError, OSError) as error:
        print(f"nightly: {error}")
        return 1
    finally:
        store.close()
    print(f"nightly: content {report.content_id[:12]} through event {report.exported_through}")
    print(f"human: {'written' if report.human_written else 'unchanged'} ({len(report.human_changed)} file(s))")
    print(f"backup: {'written' if report.backup_written else 'unchanged'} at {report.nightly}")
    if report.monthly is not None:
        print(f"monthly: {report.monthly}")
    print(f"retained: {len(report.retained_nightly)} nightly, {len(report.retained_monthly)} monthly")
    print(f"nightly: verified at {report.last_verified_export_at}")
    return 0


def cmd_drill(args: argparse.Namespace) -> int:
    """Restore the newest and oldest retained backups and check each alone."""
    try:
        store = LiveStore.open(Path(args.path), app_version=app_version())
    except SchemaError as error:
        print(f"drill: {error}")
        return 1
    try:
        paths = LoftPaths(
            human_archive_dir=Path(args.human),
            backup_dir=Path(args.backup),
            nightly_staging=Path(args.staging),
        )
        report = NightlyJob(store, paths).drill()
    except NightlyError as error:
        print(f"drill: {error}")
        return 1
    finally:
        store.close()
    for path in report.restored:
        print(f"drill: restored {path}")
    for finding in report.findings:
        print(f"drill: {finding}")
    print(f"drill: {'ok' if report.ok else 'FAILED'}")
    return 0 if report.ok else 1


def cmd_export(args: argparse.Namespace) -> int:
    """Write the human archive (the document leg and the views)."""
    try:
        store = LiveStore.open(Path(args.path), app_version=app_version())
    except SchemaError as error:
        print(f"export: {error}")
        return 1
    try:
        archive = HumanArchive(store, Path(args.out))
        try:
            report = archive.write()
        except (ExportError, OSError) as error:
            print(f"export: {error}")
            return 1
        for key, value in sorted(report.counts.to_dict().items()):
            print(f"{key}: {value}")
        print(f"export: {report.files} file(s) written to {report.out}")
        if not args.verify:
            return 0
        check = archive.verify()
        for finding in check.findings:
            print(f"verify: {finding}")
        print(f"verify: {'ok' if check.ok else 'FAILED'}")
        return 0 if check.ok else 1
    finally:
        store.close()


def cmd_backup(args: argparse.Namespace) -> int:
    """Write the operational backup and optionally restore-verify it."""
    try:
        store = LiveStore.open(Path(args.path), app_version=app_version())
    except SchemaError as error:
        print(f"backup: {error}")
        return 1
    try:
        backup = OperationalBackup(store, Path(args.out))
        try:
            report = backup.write()
        except (BackupError, OSError) as error:
            print(f"backup: {error}")
            return 1
        for key, value in sorted(report.counts.items()):
            print(f"{key}: {value}")
        print(f"backup: {report.files} file(s), exported through {report.exported_through}")
        if not args.verify:
            return 0
        check = backup.verify()
        for finding in check.findings:
            print(f"verify: {finding}")
        print(f"verify: {'ok' if check.ok else 'FAILED'}")
        return 0 if check.ok else 1
    finally:
        store.close()


def cmd_gedcom(args: argparse.Namespace) -> int:
    if args.action == "export":
        return _gedcom_export(args.folder, args.path)

    # import: the GEDCOM file -> a self-contained island folder of record
    # files (people.json + places.json — the same file names as the archive's records).
    # The folder is the import's storage — NO destination coupling, all
    # entries are created at import, places included. A target that
    # exists and is non-empty is refused: another import of the same file
    # = another identical structure elsewhere.
    target = Path(args.folder)
    # a target that exists is refused unless it is an EMPTY folder — a
    # regular file (a swapped argument) refuses cleanly, never a traceback
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        print(
            f"refusing: {args.folder} exists and is not an empty folder — import into a fresh folder",
            file=sys.stderr,
        )
        return 1
    text = Path(args.file).read_text(encoding="utf-8")
    shapes = GedcomDocument.from_text(text).wire_shapes()
    target.mkdir(parents=True, exist_ok=True)
    shapes.write(target)
    print(
        f"imported {args.file}: {len(shapes.people)} people, "
        f"{len(shapes.relationships)} relationships, {len(shapes.places)} places -> {args.folder}"
    )
    return 0


def _refuse(message: str) -> int:
    """Refuse the command: the reason on stderr, exit code 1 — every
    import/export refusal ends the same way, only the reason differs."""
    print(f"refusing: {message}", file=sys.stderr)
    return 1


def _gedcom_export(folder_arg: str, path_arg: str) -> int:
    """The island export — re-emit an import folder's confirmed subset as
    GEDCOM 7.0. The four swap-refusals run BEFORE anything is written: a
    swapped command cannot make a mess."""
    folder = Path(folder_arg)
    dest = Path(path_arg)
    # 1. the first argument must BE an import folder: not a bare file, not
    #    a folder without the imported structure
    if (
        not folder.is_dir()
        or not (folder / GedcomShapes.PEOPLE_FILE).is_file()
        or not (folder / GedcomShapes.PLACES_FILE).is_file()
    ):
        return _refuse(
            f"{folder_arg} is not an import folder (needs {GedcomShapes.PEOPLE_FILE} + {GedcomShapes.PLACES_FILE})"
        )
    # 2. the destination must not be the import folder or any path inside
    #    it — the source island stays untouched
    dest_resolved = dest.resolve()
    folder_resolved = folder.resolve()
    if dest_resolved == folder_resolved or folder_resolved in dest_resolved.parents:
        return _refuse(f"{path_arg} is the import folder or a path inside it")
    # 3. an existing directory, 4. an existing file — no silent overwrite
    if dest.is_dir():
        return _refuse(f"{path_arg} is an existing directory")
    if dest.exists():
        return _refuse(f"{path_arg} exists — no silent overwrite")
    # 5. the destination's parent must exist — a swapped/mistyped path
    #    with a missing parent would crash with FileNotFoundError, never
    #    a clean refusal (review-bot finding)
    if not dest.parent.is_dir():
        return _refuse(f"{path_arg}'s parent directory does not exist")
    dest.write_text(GedcomDocument.from_shapes(GedcomShapes.read(folder)).to_text(), encoding="utf-8")
    print(f"wrote GEDCOM 7.0 to {path_arg}")
    return 0


def cmd_cutover(args: argparse.Namespace) -> int:
    """Run the B7-ii read flip: rebuild, parity, backup, flag, publish, freeze."""
    paths = LoftPaths(
        archive_dir=Path(args.archive),
        human_archive_dir=Path(args.human),
        backup_dir=Path(args.backup),
        nightly_staging=Path(args.staging),
    )
    return ReadCutover(
        database=Path(args.db),
        data_dir=Path(args.data),
        env_file=Path(args.env_file),
        paths=paths,
    ).run()


def cmd_parity(args: argparse.Namespace) -> int:
    """B7's gate: derive the published JSON from the file archive and the live
    database and diff them. Zero differences is what lets the reads flip."""
    archive = _archive(args.archive)
    database = Path(args.db)
    if not database.is_file():
        print(f"parity: no live database at {database} — run migrate first")
        return 1
    live = LiveStore.open(database, app_version=app_version())
    try:
        return check_parity(archive, live)
    finally:
        live.close()


def cmd_repair_review(args: argparse.Namespace) -> int:
    """Recover orphan work directories missing from the registry and import them."""
    path = Path(args.path)
    if not path.is_file():
        print(f"repair-review: no live database at {path}")
        return 1
    store: LiveStore | None = None
    try:
        store = LiveStore.open(path, app_version=app_version())
        report = repair_review(
            store,
            workspace=Path(args.workspace),
            scan_area=Path(args.scan_area),
            backup_marker=Path(args.marker),
            dry_run=args.dry_run,
        )
    except (LiveError, RepairError, OSError, ValueError) as error:
        print(f"repair-review: {error}")
        return 1
    finally:
        if store is not None:
            store.close()
    for item in report.recovered:
        print(f"repair-review: recovered {item.batch_id} from {item.source}")
    if report.imported is not None:
        for key, value in sorted(report.imported.counts.items()):
            print(f"{key}: {value}")
        for mismatch in report.imported.mismatches:
            print(f"repair-review: {mismatch}")
    if report.dry_run:
        print(f"repair-review: {len(report.recovered)} orphan batch(es) — dry run, nothing written")
    else:
        print(
            f"repair-review: recovered {len(report.recovered)} batch(es), opened {len(report.claims_opened)} claim(s)"
        )
    return 1 if report.imported is not None and report.imported.mismatches else 0


def _publish_command(sub: Any) -> None:
    """`loft publish` — regenerate the projection from the archive."""
    p = _command(sub, name="publish", help_text="regenerate the projection (app/data) from the archive", fn=cmd_publish)
    p.add_argument("--archive", default=str(LoftPaths.ARCHIVE_DIR))
    p.add_argument("--data", default="app/data")
    p.add_argument(
        "--db",
        default=str(default_database_path()),
        help="the live database the read flag publishes from (B7)",
    )


def _publish_read_model_command(sub: Any) -> None:
    """`loft publish-read-model` — the dated R2 release from the live DB."""
    p = _command(
        sub,
        name="publish-read-model",
        help_text="publish the live database as a dated R2 read-model release",
        fn=cmd_publish_read_model,
    )
    p.add_argument("--path", default=str(default_database_path()))
    p.add_argument("--release", default="", help="an explicit release id (default: the UTC clock)")


def _parity_command(sub: Any) -> None:
    """`loft parity` — B7's read-parity gate over the published JSON."""
    p = _command(
        sub,
        name="parity",
        help_text="diff the published JSON from the database against the file archive",
        fn=cmd_parity,
    )
    p.add_argument("--archive", default=str(LoftPaths.ARCHIVE_DIR))
    p.add_argument("--db", default=str(default_database_path()))


def _cutover_command(sub: Any) -> None:
    """`loft cutover` — the B7-ii read flip in runbook order."""
    p = _command(
        sub,
        name="cutover",
        help_text="flip reads to the live database: rebuild, parity, backup, flag, publish, freeze",
        fn=cmd_cutover,
    )
    p.add_argument("--archive", default=str(LoftPaths.ARCHIVE_DIR))
    p.add_argument("--db", default=str(default_database_path()))
    p.add_argument("--data", default="app/data")
    p.add_argument("--env-file", default=".env")
    p.add_argument("--human", default=str(LoftPaths.HUMAN_ARCHIVE_DIR))
    p.add_argument("--backup", default=str(LoftPaths.BACKUP_DIR))
    p.add_argument("--staging", default=str(LoftPaths.NIGHTLY_STAGING))


def _serve_command(sub: Any) -> None:
    """`loft serve` — the app and the live write surface."""
    p = _command(sub, name="serve", help_text="serve the app (no-cache) with the memory-capture API", fn=cmd_serve)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8124)
    p.add_argument("--archive", default=str(LoftPaths.ARCHIVE_DIR))
    p.add_argument("--data", default="app/data")
    p.add_argument("--app", default=str(Repo.APP))
    p.add_argument(
        "--db",
        default=str(default_database_path()),
        help="the live database the identity surface writes through (B1)",
    )
    p.add_argument("--reload", action="store_true", help="auto-reload the backend on source changes (make serve)")


def _capture_memory_command(sub: Any) -> None:
    """`loft capture-memory` — capture one account as a memory."""
    p = _command(
        sub,
        name="capture-memory",
        help_text="capture a narrator's memory from an account (file or -)",
        fn=cmd_capture_memory,
    )
    p.add_argument("account", help="the narrator's account text, or - for stdin")
    p.add_argument("--who", default="")
    p.add_argument("--anchor", default="", help="JSON anchor context (item/person/theme)")
    p.add_argument("--status", default="draft", choices=["draft", "catalogued"])
    p.add_argument("--archive", default=str(LoftPaths.ARCHIVE_DIR))


def _work_command(sub: Any) -> None:
    """`loft work` — the machine stages for dropped scans."""
    p = _command(
        sub,
        name="work",
        help_text="run the machine stages for dropped scans — one sweep, or --watch",
        fn=cmd_work,
    )
    p.add_argument("--scan-area", default=str(LoftPaths.USER_SCAN_AREA), help="the folder the scanner drops piles into")
    p.add_argument("--batch", default="", help="work one batch only (its id, as the registry names it)")
    p.add_argument(
        "--db",
        default=str(default_database_path()),
        help="the live database the adoption writes through (B6a)",
    )
    p.add_argument(
        "--plan",
        action="store_true",
        help="print what each batch still needs, run nothing",
    )
    p.add_argument(
        "--watch",
        type=float,
        default=0.0,
        help="reconcile on file changes, with a full resync every N seconds (0 = one sweep)",
    )
    p.add_argument(
        "--requeue",
        default="",
        metavar="BATCH_ID",
        help="put one batch back in the queue before the sweep (a batch a person has finished with, or a dead pass)",
    )
    p.add_argument(
        "--reread",
        default="",
        metavar="PAGE",
        help="re-read one page of --batch now, whatever stage it is at (the forced read: the sweep skips "
        "pages it has already read, so a page whose reading a fix has outdated needs this)",
    )


def _db_command(sub: Any) -> None:
    """`loft db` — the live database's own actions."""
    p = sub.add_parser("db", help="the live database")
    db = p.add_subparsers(dest="db_action", required=True)
    pi = _command(db, name="init", help_text="create the live database from schema/", fn=cmd_db_init)
    pi.add_argument("--path", default=str(default_database_path()))


def _account_command(sub: Any) -> None:
    """`loft account` — the LAN accounts mirror's invite and lifecycle."""
    p = sub.add_parser("account", help="the LAN accounts mirror: invite, link, disable, list")
    actions = p.add_subparsers(dest="account_action", required=True)
    pi = _command(actions, name="invite", help_text="invite an email for a person", fn=cmd_account)
    pi.add_argument("email", help="the Google account email")
    pi.add_argument("--person", required=True, help="the person id the account resolves to")
    pi.add_argument("--role", default="curator", choices=("owner", "curator", "viewer"))
    pi.add_argument("--account-id", default="", help="the stable account id (default: generated)")
    pi.add_argument("--path", default=str(default_database_path()))
    pl = _command(actions, name="link", help_text="point an account at a person", fn=cmd_account)
    pl.add_argument("account_id", help="the account id")
    pl.add_argument("--person", required=True, help="the person id the account resolves to")
    pl.add_argument("--path", default=str(default_database_path()))
    pd = _command(actions, name="disable", help_text="disable an account", fn=cmd_account)
    pd.add_argument("account_id", help="the account id")
    pd.add_argument("--path", default=str(default_database_path()))
    pe = _command(actions, name="enable", help_text="re-enable an account", fn=cmd_account)
    pe.add_argument("account_id", help="the account id")
    pe.add_argument("--path", default=str(default_database_path()))
    psync = _command(actions, name="sync", help_text="mirror the remote Worker's accounts", fn=cmd_account)
    psync.add_argument("--path", default=str(default_database_path()))
    plist = _command(actions, name="list", help_text="list the mirrored accounts", fn=cmd_account)
    plist.add_argument("--path", default=str(default_database_path()))


def _sync_command(sub: Any) -> None:
    """`loft sync` — drain the Worker's outbox through the local service."""
    p = _command(sub, name="sync", help_text="drain the remote outbox through the local service", fn=cmd_sync)
    p.add_argument("--service-url", default="", help="the local service base URL (default: THE_LOFT_SERVICE_URL)")


def _verify_command(sub: Any) -> None:
    """`loft verify` — the live database's schema and pragmas, or its gates."""
    p = _command(sub, name="verify", help_text="verify the live database", fn=cmd_verify)
    p.add_argument("--schema", action="store_true", help="verify the schema, pragmas and migration head")
    p.add_argument("--gates", action="store_true", help="re-check the store's content shas and document authority")
    p.add_argument("--path", default=str(default_database_path()))


def _migrate_command(sub: Any) -> None:
    """`loft migrate` — the one-time archive and workspace import."""
    p = _command(
        sub,
        name="migrate",
        help_text="import the archive and workspace into the live database",
        fn=cmd_migrate,
    )
    p.add_argument("--path", default=str(default_database_path()))
    p.add_argument("--archive", default=str(LoftPaths.ARCHIVE_DIR))
    p.add_argument("--workspace", default=str(LoftPaths.WORKSPACE))
    p.add_argument("--marker", required=True, help="the verified backup marker (TECHSPEC/11 §Preconditions)")
    p.add_argument("--dry-run", action="store_true", help="print the operation list and write nothing")
    p.add_argument("--verify", action="store_true", help="run the A7 verification gate after the import")


def _rebuild_command(sub: Any) -> None:
    """`loft rebuild` — replay the projections from the event log."""
    p = _command(
        sub,
        name="rebuild",
        help_text="drop every projection, replay the event log and compare",
        fn=cmd_rebuild,
    )
    p.add_argument("--path", default=str(default_database_path()))


def _withdraw_command(sub: Any) -> None:
    """`loft withdraw` — undo one bad change, or one build's changes, with a compensating change."""
    p = _command(
        sub,
        name="withdraw",
        help_text="withdraw a bad change or build: compensate it with later events and mark it",
        fn=cmd_withdraw,
    )
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--change", help="the change to withdraw")
    target.add_argument("--release", help="the build id whose changes to withdraw (the events' app_version)")
    p.add_argument("--reason", required=True, help="why the change is withdrawn")
    p.add_argument("--actor", default="review", help="who withdraws it (a person id)")
    p.add_argument("--force", action="store_true", help="restore over a later edit and record the field")
    p.add_argument("--path", default=str(default_database_path()))
    p.add_argument("--archive", default=str(LoftPaths.ARCHIVE_DIR))
    p.add_argument("--work", default=str(LoftPaths.WORK_DIR))
    p.add_argument("--registry", default=str(LoftPaths.REGISTRY_DIR))


def _archive_command(
    sub: Any,
    *,
    name: str,
    help_text: str,
    fn: Callable[[argparse.Namespace], int],
    verify_help: str,
) -> None:
    """One of the archive's two directory writers (export, backup) — the same
    --out/--path/--verify shape, with the command's own help and verifier."""
    p = _command(sub, name=name, help_text=help_text, fn=fn)
    p.add_argument("--out", required=True, help="an empty scratch directory; never the live tree")
    p.add_argument("--path", default=str(default_database_path()))
    p.add_argument("--verify", action="store_true", help=verify_help)


def _export_command(sub: Any) -> None:
    """`loft export` — the human archive."""
    _archive_command(
        sub,
        name="export",
        help_text="write the human archive (the dated document leg, views, manifest)",
        fn=cmd_export,
        verify_help="verify the written tree and manifest",
    )


def _backup_command(sub: Any) -> None:
    """`loft backup` — the operational backup."""
    _archive_command(
        sub,
        name="backup",
        help_text="write the operational backup (dump, content, events, schema)",
        fn=cmd_backup,
        verify_help="restore the dump into a scratch DB and compare",
    )


def _nightly_command(sub: Any) -> None:
    """`loft nightly` — the nightly export/backup/retention run."""
    p = _command(
        sub,
        name="nightly",
        help_text="export, back up, verify and retain — the systemd timer's command",
        fn=cmd_nightly,
    )
    p.add_argument("--path", default=str(default_database_path()))
    p.add_argument("--human", default=str(LoftPaths.HUMAN_ARCHIVE_DIR))
    p.add_argument("--backup", default=str(LoftPaths.BACKUP_DIR))
    p.add_argument("--staging", default=str(LoftPaths.NIGHTLY_STAGING))
    p.add_argument("--monthly-keep", type=int, default=2)


def _drill_command(sub: Any) -> None:
    """`loft drill` — restore the newest and oldest retained backups."""
    p = _command(
        sub,
        name="drill",
        help_text="restore the newest and oldest retained backup and verify each",
        fn=cmd_drill,
    )
    p.add_argument("--path", default=str(default_database_path()))
    p.add_argument("--human", default=str(LoftPaths.HUMAN_ARCHIVE_DIR))
    p.add_argument("--backup", default=str(LoftPaths.BACKUP_DIR))
    p.add_argument("--staging", default=str(LoftPaths.NIGHTLY_STAGING))


def _gedcom_command(sub: Any) -> None:
    """`loft gedcom` — the interchange format's import and export."""
    p = sub.add_parser(
        "gedcom",
        help="GEDCOM 7.0 interchange — import a file into a folder (the island), or export its confirmed subset",
    )
    g = p.add_subparsers(dest="gedcom_action", required=True)
    pi = _command(
        g,
        name="import",
        help_text="parse a GEDCOM 7 file into a self-contained folder of record files",
        fn=cmd_gedcom,
        action="import",
    )
    pi.add_argument("file", help="the GEDCOM file to read")
    pi.add_argument("folder", help="the import folder to write (refused when it exists and is not empty)")
    pe = g.add_parser("export", help="re-emit an import folder's confirmed subset as GEDCOM 7.0")
    pe.add_argument("folder", help="the import folder to read")
    pe.add_argument("path", help="the GEDCOM file to write (must not exist)")
    pe.set_defaults(fn=cmd_gedcom, action="export")


def _repair_review_command(sub: Any) -> None:
    """`loft repair-review` — recover orphan work directories into the review."""
    p = _command(
        sub,
        name="repair-review",
        help_text="recover orphan work batches missing from the registry and import them",
        fn=cmd_repair_review,
    )
    p.add_argument("--path", default=str(default_database_path()))
    p.add_argument("--workspace", default=str(LoftPaths.WORKSPACE))
    p.add_argument("--scan-area", default=str(LoftPaths.USER_SCAN_AREA))
    p.add_argument("--marker", required=True, help="the verified backup marker (TECHSPEC/11 §Preconditions)")
    p.add_argument("--dry-run", action="store_true", help="print what would be recovered and write nothing")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="loft", description="The Loft archive tools — one surface.")
    sub = parser.add_subparsers(dest="command", required=True)
    _publish_command(sub)
    _publish_read_model_command(sub)
    _parity_command(sub)
    _cutover_command(sub)
    _serve_command(sub)
    _capture_memory_command(sub)
    _work_command(sub)
    _db_command(sub)
    _account_command(sub)
    _sync_command(sub)
    _verify_command(sub)
    _migrate_command(sub)
    _repair_review_command(sub)
    _rebuild_command(sub)
    _withdraw_command(sub)
    _export_command(sub)
    _backup_command(sub)
    _nightly_command(sub)
    _drill_command(sub)
    _gedcom_command(sub)
    return parser


def main(argv: list[str] | None = None) -> int:
    # the server's diagnostics must be visible — the auth flows log their
    # outcomes at INFO
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = build_parser().parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
