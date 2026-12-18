"""Where an interjection goes: the offset after the words the model quoted.

The quote is the model's evidence for the point, and it is matched at word
boundaries against the row it names — a unique run of the row's words places the
point, anything else leaves it unset for the reviewer. The offsets below are
asserted against the string they index, because an off-by-one here is a point
one character into a word.
"""

from __future__ import annotations

from loft.document.transcript.point_after import point_after

ROW = "we played the Viols who Michael Tippett coached"


def test_a_unique_quote_places_the_point_after_its_last_word() -> None:
    offset = point_after(ROW, "Viols who")
    assert offset == ROW.index("who") + len("who")
    assert ROW[:offset].endswith("who")
    assert ROW[offset:].startswith(" Michael")


def test_case_punctuation_and_the_apostrophe_do_not_hide_the_quote() -> None:
    """The model's quote is read as words, not as bytes: its capitalisation, the
    comma it adds and the curly apostrophe are the row's own words."""
    row = "it was Myra’s idea, she said"
    offset = point_after(row, "myra's idea,")
    assert offset == row.index("idea") + len("idea")
    assert point_after("don’t go", "DON'T") == len("don’t")


def test_a_quote_the_row_does_not_contain_places_nothing() -> None:
    assert point_after(ROW, "Bach coached") is None
    assert point_after(ROW, "") is None
    assert point_after(ROW, None) is None
    assert point_after("", "who") is None


def test_a_quote_the_row_contains_twice_places_nothing() -> None:
    """Two places the quote names is no place: the reviewer places the point
    rather than the reader picking one silently."""
    assert point_after("the cat sat and the cat slept", "the cat") is None


def test_a_point_at_the_very_start_is_after_the_first_word() -> None:
    assert point_after("Dear Jean, I write", "Dear") == len("Dear")
