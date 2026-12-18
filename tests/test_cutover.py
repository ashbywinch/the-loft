"""The B7-ii cutover — rebuild, parity, backup, flag, publish, freeze."""

from __future__ import annotations

import json
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from loft.archive.migrate import migrate
from loft.archive.operational import LastVerifiedExport
from loft.cli.cli import main
from loft.cli.cutover import ReadCutover
from loft.cli.environment_file import EnvironmentFile
from loft.live.store import LiveStore
from loft.records.loft_paths import LoftPaths
from tests.live.test_migrate import _fixture


def _thaw(root: Path) -> None:
    """Restore write bits so pytest can clean the frozen test archive up."""
    if not root.exists():
        return
    for path in (root, *root.rglob("*")):
        if not path.is_symlink():
            mode = path.lstat().st_mode & 0o7777
            if not mode & 0o200:
                path.chmod(mode | 0o200)


def _migrated(tmp_path: Path) -> tuple[Path, Path, Path]:
    archive, workspace, marker = _fixture(tmp_path)
    database = tmp_path / "loft.db"
    store = LiveStore.create(database, app_version="test")
    try:
        migrate(store, archive_dir=archive, workspace=workspace, backup_marker=marker)
    finally:
        store.close()
    return archive, database, workspace


def _paths(tmp_path: Path, archive: Path) -> LoftPaths:
    return LoftPaths(
        archive_dir=archive,
        human_archive_dir=tmp_path / "human",
        backup_dir=tmp_path / "backup",
        nightly_staging=tmp_path / "staging",
    )


def test_cutover_flips_publish_and_freezes(tmp_path: Path) -> None:
    archive, database, _ = _migrated(tmp_path)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# the family's settings\n"
        "OPENAI_BASE_URL=https://gateway.invalid/v1\n"
        "LOFT_READ_DB=0\n"
        "THE_LOFT_SESSION_SECRET=keep-me\n",
        encoding="utf-8",
    )
    env_file.chmod(0o600)
    data = tmp_path / "app-data"
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    cutover = ReadCutover(
        database=database,
        data_dir=data,
        env_file=env_file,
        paths=_paths(tmp_path, archive),
        now=lambda: now,
    )
    try:
        assert cutover.run() == 0
        env_text = env_file.read_text(encoding="utf-8")
        assert env_text == (
            "# the family's settings\n"
            "OPENAI_BASE_URL=https://gateway.invalid/v1\n"
            "LOFT_READ_DB=1\n"
            "THE_LOFT_SESSION_SECRET=keep-me\n"
        )
        assert stat.S_IMODE(env_file.stat().st_mode) == 0o600
        assert json.loads((data / "index.json").read_text(encoding="utf-8"))["items"][0]["id"] == "item-1"
        assert json.loads((data / "transcripts.json").read_text(encoding="utf-8")) == {
            "item-1": "Dear friend,\n\nThe words.\n"
        }
        continuity = json.loads((data / "continuity.json").read_text(encoding="utf-8"))
        assert continuity["last_verified_export_at"] == now.isoformat()
        assert (tmp_path / "backup" / "nightly" / "2026-12-18" / "db-manifest.json").is_file()
        assert (tmp_path / "backup" / "monthly" / "2026-12" / "db-manifest.json").is_file()
        assert (tmp_path / "human" / "manifest.json").is_file()
        store = LiveStore.open(database, app_version="test")
        try:
            marker = LastVerifiedExport.read(store.connection)
        finally:
            store.close()
        assert marker is not None and marker.at == now.isoformat()
        for path in (archive, *archive.rglob("*")):
            if not path.is_symlink():
                assert path.stat().st_mode & 0o222 == 0, f"{path} is still writable"
        try:
            (archive / "people.json").write_text("{}", encoding="utf-8")
            raise AssertionError("the frozen archive stayed writable")
        except PermissionError:
            pass
    finally:
        _thaw(archive)


def test_a_parity_gap_stops_before_the_flag_and_freeze(tmp_path: Path) -> None:
    archive, database, _ = _migrated(tmp_path)
    themes = archive / "themes.json"
    data = json.loads(themes.read_text(encoding="utf-8"))
    data["themes"][0]["title"] = "Changed after the import"
    themes.write_text(json.dumps(data, indent=1), encoding="utf-8")
    env_file = tmp_path / ".env"
    original_env = "LOFT_READ_DB=0\nKEEP=1\n"
    env_file.write_text(original_env, encoding="utf-8")
    data_dir = tmp_path / "app-data"
    cutover = ReadCutover(
        database=database,
        data_dir=data_dir,
        env_file=env_file,
        paths=_paths(tmp_path, archive),
        now=lambda: datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
    )
    assert cutover.run() == 1
    assert env_file.read_text(encoding="utf-8") == original_env
    assert not (data_dir / "index.json").exists()
    assert not (tmp_path / "backup" / "nightly").exists()
    assert archive.stat().st_mode & 0o222
    assert themes.stat().st_mode & 0o222


def test_cutover_runs_from_the_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    archive, database, _ = _migrated(tmp_path)
    env_file = tmp_path / ".env"
    env_file.write_text("LOFT_READ_DB=0\n", encoding="utf-8")
    data = tmp_path / "cli-data"
    args = [
        "cutover",
        "--archive",
        str(archive),
        "--db",
        str(database),
        "--data",
        str(data),
        "--env-file",
        str(env_file),
        "--human",
        str(tmp_path / "human"),
        "--backup",
        str(tmp_path / "backup"),
        "--staging",
        str(tmp_path / "staging"),
    ]
    try:
        assert main(args) == 0
        output = capsys.readouterr().out
        assert "cutover: rebuilt the live projections" in output
        assert "parity: " in output and "equal" in output
        assert "cutover: complete" in output
        assert env_file.read_text(encoding="utf-8") == "LOFT_READ_DB=1\n"
        assert (data / "index.json").is_file()
    finally:
        _thaw(archive)


def test_environment_file_preserves_every_other_line_and_mode(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("# keep\nFOO=bar", encoding="utf-8")
    path.chmod(0o600)
    env = EnvironmentFile(path)
    assert env.enable_database_reads() is True
    assert path.read_text(encoding="utf-8") == "# keep\nFOO=bar\nLOFT_READ_DB=1\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert env.enable_database_reads() is False
    assert path.read_text(encoding="utf-8") == "# keep\nFOO=bar\nLOFT_READ_DB=1\n"


def test_environment_file_replaces_one_exported_flag_and_drops_duplicates(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("export LOFT_READ_DB=0\nKEEP=1\nLOFT_READ_DB=no\n", encoding="utf-8")
    env = EnvironmentFile(path)
    assert env.enable_database_reads() is True
    assert path.read_text(encoding="utf-8") == "export LOFT_READ_DB=1\nKEEP=1\n"
