"""Tests for the loft CLI surface (loft/cli/cli.py): the argument wiring the
subcommands promise, and the database bootstrap that runs without a model or
the archive."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from loft.cli.cli import build_parser, cmd_work, main
from loft.live.paths import default_database_path
from loft.live.store import LiveStore
from loft.records.loft_paths import LoftPaths


def test_capture_memory_keeps_its_full_argument_surface() -> None:
    """capture-memory's handler reads status and archive — the subparser
    must still offer them (a parser that accepts fewer args than the
    handler reads crashes with AttributeError at runtime)."""
    args = build_parser().parse_args(["capture-memory", "-", "--status", "catalogued", "--archive", "somewhere"])
    assert args.status == "catalogued"
    assert args.archive == "somewhere"
    assert args.who == "" and args.anchor == ""  # defaults intact


def test_serve_can_bind_the_live_database() -> None:
    """B1: `loft serve --db` is the identity write flip — the path parses and
    defaults to the live database's home."""
    from loft.live.paths import default_database_path

    args = build_parser().parse_args(["serve"])
    assert args.fn.__name__ == "cmd_serve"
    assert args.db == str(default_database_path())
    args = build_parser().parse_args(["serve", "--db", "/tmp/loft.db"])
    assert args.db == "/tmp/loft.db"


def test_plan_writes_nothing(tmp_path: Path) -> None:
    """`loft work --plan` answers what each batch needs and writes nothing: the
    live sync must not run before the plan returns."""
    paths = LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "archive",
    )
    paths.registry_dir.mkdir(parents=True)
    record = {
        "batch_id": "adopt-0001",
        "path": str(tmp_path / "pile"),
        "status": "pending",
        "arrived_at": "2026-12-03T10:00:00+00:00",
        "pages": {"p1.jpg": "hash-1"},
        "fingerprint": ["hash-1"],
    }
    _ = (paths.registry_dir / "adopt-0001.json").write_text(json.dumps(record), encoding="utf-8")
    store = LiveStore.in_memory(app_version="test")
    try:
        args = argparse.Namespace(scan_area=str(paths.scan_area), db="", plan=True, batch="", requeue="", watch=0.0)
        assert cmd_work(args, _paths=paths, _live=store) == 0
        assert store.batches.get("adopt-0001") is None
    finally:
        store.close()


def test_publish_can_read_the_live_database() -> None:
    """B7's flag path: publish parses the database it would read from."""
    from loft.live.paths import default_database_path

    args = build_parser().parse_args(["publish"])
    assert args.fn.__name__ == "cmd_publish"
    assert args.db == str(default_database_path())
    args = build_parser().parse_args(["publish", "--db", "/tmp/loft.db"])
    assert args.db == "/tmp/loft.db"


def test_parity_is_wired_to_the_database() -> None:
    from loft.live.paths import default_database_path

    args = build_parser().parse_args(["parity"])
    assert args.fn.__name__ == "cmd_parity"
    assert args.db == str(default_database_path())


def test_cutover_is_wired_to_the_flip_paths() -> None:
    args = build_parser().parse_args(["cutover", "--db", "loft.db", "--data", "out", "--env-file", ".env.test"])
    assert args.fn.__name__ == "cmd_cutover"
    assert args.db == "loft.db" and args.data == "out" and args.env_file == ".env.test"
    default = build_parser().parse_args(["cutover"])
    assert default.db == str(default_database_path())
    assert default.data == "app/data" and default.env_file == ".env"


def test_gedcom_subcommands_are_wired() -> None:
    """The island commands parse into the gedcom action and its paths."""
    args = build_parser().parse_args(["gedcom", "import", "in.ged", "folder"])
    assert args.fn.__name__ == "cmd_gedcom" and args.action == "import"
    assert args.file == "in.ged" and args.folder == "folder"
    args = build_parser().parse_args(["gedcom", "export", "folder", "out.ged"])
    assert args.fn.__name__ == "cmd_gedcom" and args.action == "export"
    assert args.folder == "folder" and args.path == "out.ged"


def test_work_is_wired_to_the_scan_pickup() -> None:
    """`loft work` parses into the worker's scan area, and one sweep by default
    (a watcher is opt-in: --watch N)."""
    args = build_parser().parse_args(["work"])
    assert args.fn.__name__ == "cmd_work"
    assert args.watch == 0.0
    args = build_parser().parse_args(["work", "--scan-area", "/tmp/scans", "--watch", "30"])
    assert args.scan_area == "/tmp/scans"
    assert args.watch == 30.0
    args = build_parser().parse_args(["work", "--db", "/tmp/loft.db"])
    assert args.db == "/tmp/loft.db"


def test_work_can_requeue_one_batch_by_id() -> None:
    """A legacy `review` batch (or one a dead pass left behind) re-enters the
    queue explicitly; a plain sweep requeues nothing."""
    args = build_parser().parse_args(["work", "--requeue", "adopt-20260813-201004"])
    assert args.requeue == "adopt-20260813-201004"
    assert build_parser().parse_args(["work"]).requeue == ""


def test_db_init_and_verify_are_wired(tmp_path: Path) -> None:
    path = tmp_path / "loft.db"
    init = build_parser().parse_args(["db", "init", "--path", str(path)])
    assert init.fn.__name__ == "cmd_db_init" and init.path == str(path)
    verify = build_parser().parse_args(["verify", "--schema", "--path", str(path)])
    assert verify.fn.__name__ == "cmd_verify" and verify.schema is True
    gates = build_parser().parse_args(["verify", "--gates", "--path", str(path)])
    assert gates.fn.__name__ == "cmd_verify" and gates.gates is True


def test_publish_read_model_command_is_wired() -> None:
    args = build_parser().parse_args(["publish-read-model", "--path", "loft.db", "--release", "r1"])
    assert args.fn.__name__ == "cmd_publish_read_model" and args.release == "r1"


def test_account_commands_are_wired() -> None:
    args = build_parser().parse_args(["account", "invite", "aria@example.com", "--person", "p-aria"])
    assert args.fn.__name__ == "cmd_account" and args.email == "aria@example.com" and args.person == "p-aria"
    assert build_parser().parse_args(["account", "disable", "acct-1"]).fn.__name__ == "cmd_account"
    assert build_parser().parse_args(["account", "list"]).fn.__name__ == "cmd_account"
    sync_args = build_parser().parse_args(["account", "sync"])
    assert sync_args.fn.__name__ == "cmd_account" and sync_args.account_action == "sync"


def test_an_account_can_be_invited_disabled_and_listed_from_the_cli(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from loft.records.records import Person

    path = tmp_path / "loft.db"
    assert main(["db", "init", "--path", str(path)]) == 0
    store = LiveStore.open(path, app_version="test")
    try:
        with store.change(actor="import") as change:
            change.people.save(Person.from_dict({"id": "p-aria", "name": "Aria Barlow", "status": "confirmed"}))
    finally:
        store.close()
    assert (
        main(
            [
                "account",
                "invite",
                "Aria@Example.com",
                "--person",
                "p-aria",
                "--account-id",
                "acct-aria",
                "--role",
                "owner",
                "--path",
                str(path),
            ]
        )
        == 0
    )
    assert "invited aria@example.com" in capsys.readouterr().out
    assert main(["account", "disable", "acct-aria", "--path", str(path)]) == 0
    assert "disabled aria@example.com" in capsys.readouterr().out
    store = LiveStore.open(path, app_version="test")
    try:
        account = store.accounts.require("acct-aria")
        assert account.email == "aria@example.com" and account.person_id == "p-aria"
        assert not account.is_active
    finally:
        store.close()
    assert main(["account", "list", "--path", str(path)]) == 0
    output = capsys.readouterr().out
    assert "acct-aria" in output and "aria@example.com" in output and "disabled" in output


def test_the_gates_pass_on_a_fresh_database(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "loft.db"
    assert main(["db", "init", "--path", str(path)]) == 0
    assert main(["verify", "--gates", "--path", str(path)]) == 0
    assert "gates ok" in capsys.readouterr().out


def test_db_init_and_verify_run(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "loft.db"
    assert main(["db", "init", "--path", str(path)]) == 0
    assert path.is_file()
    assert main(["verify", "--schema", "--path", str(path)]) == 0
    assert "schema ok" in capsys.readouterr().out


def test_migrate_and_rebuild_are_wired() -> None:
    args = build_parser().parse_args(["migrate", "--marker", "m.json", "--path", "loft.db"])
    assert args.fn.__name__ == "cmd_migrate"
    assert (args.dry_run, args.verify, args.marker) == (False, False, "m.json")
    args = build_parser().parse_args(["migrate", "--marker", "m.json", "--dry-run", "--verify"])
    assert args.dry_run is True and args.verify is True
    with pytest.raises(SystemExit):
        build_parser().parse_args(["migrate"])  # the marker is required
    args = build_parser().parse_args(["rebuild", "--path", "loft.db"])
    assert args.fn.__name__ == "cmd_rebuild" and args.path == "loft.db"
    repair = build_parser().parse_args(["repair-review", "--marker", "m.json", "--dry-run"])
    assert repair.fn.__name__ == "cmd_repair_review"
    assert repair.marker == "m.json" and repair.dry_run is True


def test_the_migration_gate_runs_from_the_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.live.test_migrate import _fixture

    archive, workspace, marker = _fixture(tmp_path)
    path = tmp_path / "loft.db"
    assert main(["db", "init", "--path", str(path)]) == 0
    common = [
        "--path",
        str(path),
        "--archive",
        str(archive),
        "--workspace",
        str(workspace),
        "--marker",
        str(marker),
    ]
    assert main(["migrate", "--dry-run", *common]) == 0
    assert "dry run, nothing written" in capsys.readouterr().out
    assert main(["migrate", "--verify", *common]) == 0
    output = capsys.readouterr().out
    assert "verify: ok" in output
    assert main(["rebuild", "--path", str(path)]) == 0
    assert "rebuild: ok" in capsys.readouterr().out


def test_export_and_backup_are_wired() -> None:
    args = build_parser().parse_args(["export", "--out", "human", "--path", "loft.db"])
    assert args.fn.__name__ == "cmd_export"
    assert (args.out, args.path, args.verify) == ("human", "loft.db", False)
    args = build_parser().parse_args(["backup", "--out", "backup", "--verify"])
    assert args.fn.__name__ == "cmd_backup" and args.verify is True
    with pytest.raises(SystemExit):
        build_parser().parse_args(["export"])  # the scratch path is required


def test_export_and_backup_run_from_the_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.live.test_migrate import _fixture

    archive, workspace, marker = _fixture(tmp_path)
    path = tmp_path / "loft.db"
    assert main(["db", "init", "--path", str(path)]) == 0
    common = [
        "--path",
        str(path),
        "--archive",
        str(archive),
        "--workspace",
        str(workspace),
        "--marker",
        str(marker),
    ]
    assert main(["migrate", *common]) == 0
    capsys.readouterr()
    assert main(["export", "--out", str(tmp_path / "human"), "--path", str(path), "--verify"]) == 0
    assert "export:" in capsys.readouterr().out
    assert main(["backup", "--out", str(tmp_path / "backup"), "--path", str(path), "--verify"]) == 0
    assert "verify: ok" in capsys.readouterr().out


def test_nightly_and_drill_run_from_the_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from tests.live.test_migrate import _fixture

    archive, workspace, marker = _fixture(tmp_path)
    path = tmp_path / "loft.db"
    assert main(["db", "init", "--path", str(path)]) == 0
    common = [
        "--path",
        str(path),
        "--archive",
        str(archive),
        "--workspace",
        str(workspace),
        "--marker",
        str(marker),
    ]
    assert main(["migrate", *common]) == 0
    capsys.readouterr()
    paths = [
        "--path",
        str(path),
        "--human",
        str(tmp_path / "human"),
        "--backup",
        str(tmp_path / "backups"),
        "--staging",
        str(tmp_path / "staging"),
    ]
    assert main(["nightly", *paths]) == 0
    out = capsys.readouterr().out
    assert "nightly: content" in out and "verified at" in out
    assert main(["drill", *paths]) == 0
    assert "drill: ok" in capsys.readouterr().out


def test_withdraw_is_wired_to_the_live_database() -> None:
    """C5a: `loft withdraw` names its change and its reason, and defaults to
    the live database — the operator's repair surface."""
    from loft.live.paths import default_database_path

    args = build_parser().parse_args(["withdraw", "--change", "c1", "--reason", "a bad import"])
    assert args.fn.__name__ == "cmd_withdraw"
    assert args.change == "c1" and args.release is None
    assert args.force is False
    assert args.path == str(default_database_path())


def test_withdraw_a_release_is_wired() -> None:
    """C5b: the same command withdraws a build — every change the events name."""
    args = build_parser().parse_args(["withdraw", "--release", "v1", "--reason", "a bad build"])
    assert args.release == "v1" and args.change is None


def test_withdraw_runs_from_the_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The command compensates the change, replays the reads and rewrites the
    old-shape identity tables the readers still parse."""
    from loft.records.records import Person

    path = tmp_path / "loft.db"
    store = LiveStore.create(path, app_version="test")
    try:
        with store.change(actor="p-keeper") as change:
            change.people.save(Person.from_dict({"id": "p-aria", "name": "Aria Barlow", "status": "confirmed"}))
        target = change.change_id
    finally:
        store.close()
    archive = tmp_path / "archive"
    args = [
        "--change",
        target,
        "--reason",
        "a bad import",
        "--path",
        str(path),
        "--archive",
        str(archive),
        "--work",
        str(tmp_path / "work"),
        "--registry",
        str(tmp_path / "registry"),
        "--actor",
        "p-keeper",
    ]
    assert main(["withdraw", *args]) == 0
    out = capsys.readouterr().out
    assert "withdraw: w-" in out and "compensates" in out
    live = LiveStore.open(path, app_version="test")
    try:
        assert live.people.get("p-aria") is None
    finally:
        live.close()
    assert (archive / "people.json").is_file()


def test_withdraw_a_release_runs_from_the_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The release path: the build id comes from the events, and every change
    that build made is compensated in one change."""
    from loft.records.records import Person

    path = tmp_path / "loft.db"
    store = LiveStore.create(path, app_version="test")
    try:
        with store.change(actor="p-keeper") as change:
            change.people.save(Person.from_dict({"id": "p-aria", "name": "Aria Barlow", "status": "confirmed"}))
        build = store.events_for("p-aria")[0]["app_version"]
    finally:
        store.close()
    args = [
        "--release",
        build,
        "--reason",
        "a bad build",
        "--path",
        str(path),
        "--archive",
        str(tmp_path / "archive"),
        "--work",
        str(tmp_path / "work"),
        "--registry",
        str(tmp_path / "registry"),
        "--actor",
        "p-keeper",
    ]
    assert main(["withdraw", *args]) == 0
    assert "compensates" in capsys.readouterr().out
    live = LiveStore.open(path, app_version="test")
    try:
        assert live.people.get("p-aria") is None
    finally:
        live.close()
