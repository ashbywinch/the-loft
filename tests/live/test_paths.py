"""The live database's paths and the read flag (B7)."""

from __future__ import annotations

from loft.live.paths import read_database_enabled


def test_the_read_flag_is_off_unless_it_says_yes() -> None:
    assert read_database_enabled({}) is False
    assert read_database_enabled({"LOFT_READ_DB": "0"}) is False
    assert read_database_enabled({"LOFT_READ_DB": "no"}) is False
    assert read_database_enabled({"LOFT_READ_DB": "1"}) is True
    assert read_database_enabled({"LOFT_READ_DB": "true"}) is True
    assert read_database_enabled({"LOFT_READ_DB": " YES "}) is True
