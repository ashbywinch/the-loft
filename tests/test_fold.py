"""The shared text fold — case- and diacritic-insensitive, punctuation kept."""

from __future__ import annotations

from loft.records.fold import fold


def test_fold_lowercases_and_strips_diacritics() -> None:
    assert fold("Ária Barlow") == "aria barlow"


def test_fold_keeps_a_names_punctuation() -> None:
    assert fold("Nora-Quinn O'Barlow") == "nora-quinn o'barlow"
