"""A3 — the identity migration's status and date mapping (TECHSPEC/11 §What maps)."""

from __future__ import annotations

from loft.live.identity_map import Disposition, date_value, disposition_of


def test_confirmed_is_knowledge_certain() -> None:
    assert disposition_of("confirmed") == Disposition("confirmed", {"basis": "knowledge", "confidence": "certain"})
    assert disposition_of(None) == Disposition("confirmed", {"basis": "knowledge", "confidence": "certain"})


def test_estimated_is_confirmed_recollection_and_keeps_its_basis() -> None:
    disposition = disposition_of("estimated", {"text": "Aunt Nora's memory", "by": "Nora", "when": "2026"})
    assert disposition.decision == "confirmed"
    assert disposition.basis["basis"] == "recollection"
    assert disposition.basis["confidence"] == "possible"
    assert disposition.basis["text"] == "Aunt Nora's memory"
    assert disposition.basis["by"] == "Nora"


def test_proposed_stays_proposed() -> None:
    assert disposition_of("proposed").decision == "proposed"


def test_exact_date_is_a_dated_value_with_parts() -> None:
    value = date_value("1963-05-14", "exact")
    assert value.type == "date"
    assert value.from_ == {"year": 1963, "month": 5, "day": 14}
    assert value.qualifier is None


def test_month_and_year_keep_the_parts_they_have() -> None:
    assert date_value("1963-05-01", "month").from_ == {"year": 1963, "month": 5}
    assert date_value("1963-01-01", "year").from_ == {"year": 1963}


def test_approx_is_about_and_bounds_are_ranges() -> None:
    assert date_value("1963-05-14", "approx").qualifier == "about"
    before = date_value("1963-05-14", "before")
    assert (before.type, before.range_, before.from_, before.to) == (
        "range",
        "before",
        None,
        {"year": 1963, "month": 5, "day": 14},
    )
    after = date_value("1963-05-14", "after")
    assert (after.range_, after.from_, after.to) == ("after", {"year": 1963, "month": 5, "day": 14}, None)
    between = date_value("1963-05-14", "between", "1964-01-02")
    assert between.range_ == "between"
    assert between.to == {"year": 1964, "month": 1, "day": 2}


def test_period_and_phrase() -> None:
    assert date_value("1963", "period").type == "period"
    assert date_value("1963", "exact", phrase="the summer of 1963").phrase == "the summer of 1963"


def test_a_date_the_standard_library_refuses_yields_no_parts() -> None:
    """The parts are parsed, never sliced (``GedcomDate.parts``): an impossible
    month or day, or a string outside the vocabulary's forms, has no parts at
    all — a guessed number would put the family's date on a date the calendar
    does not have."""
    assert date_value("1963-13", "exact").from_ == {}
    assert date_value("1963-02-30", "exact").from_ == {}
    assert date_value("about 1963", "exact").from_ == {}


def test_an_unpadded_iso_month_is_still_its_month() -> None:
    assert date_value("1963-5", "month").from_ == {"year": 1963, "month": 5}
