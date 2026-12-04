"""The live database's path and build-id defaults, and the read flag (B7)."""

from __future__ import annotations

from pathlib import Path

from loft.live.build import app_version
from loft.live.paths import default_database_path, read_database_enabled


def test_the_database_path_honours_the_override() -> None:
    assert default_database_path({"LOFT_DB_PATH": "/tmp/loft.db"}) == Path("/tmp/loft.db")


def test_the_database_path_defaults_under_the_users_data() -> None:
    expected = Path.home() / ".local" / "share" / "the-loft" / "loft.db"
    assert default_database_path({}) == expected


def test_the_app_version_honours_the_override() -> None:
    assert app_version({"LOFT_APP_VERSION": "test-build"}) == "test-build"


def test_the_read_flag_is_off_unless_it_says_yes() -> None:
    assert read_database_enabled({}) is False
    assert read_database_enabled({"LOFT_READ_DB": "0"}) is False
    assert read_database_enabled({"LOFT_READ_DB": "no"}) is False
    assert read_database_enabled({"LOFT_READ_DB": "1"}) is True
    assert read_database_enabled({"LOFT_READ_DB": "true"}) is True
    assert read_database_enabled({"LOFT_READ_DB": " YES "}) is True
