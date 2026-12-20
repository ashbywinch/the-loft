"""The surfacing quote — the document's own line naming the subject."""

from __future__ import annotations

from loft.pipeline.identify.surfacing import surfacing_quote

LETTER = (
    "From: Aria & Jack Barlow\n"
    "To: Meg Barlow\n"
    "\n"
    "My dear Meg,\n"
    "\n"
    "We came down to Mallowfield again this summer — Jack has been mending\n"
    "the clock in the village hall. Nora drove us over, and Mrs Quinn asked\n"
    "after Lily.\n"
    "\n"
    "Your loving mother,\n"
    "Aria"
)


def test_the_line_that_names_the_subject_is_the_quote() -> None:
    quote = surfacing_quote(LETTER, ("Nora",))
    assert quote == "the clock in the village hall. Nora drove us over, and Mrs Quinn asked"


def test_a_routing_header_counts_when_the_subject_is_named_only_there() -> None:
    assert surfacing_quote(LETTER, ("Aria",)) == "From: Aria & Jack Barlow"


def test_a_name_the_document_states_in_full_finds_its_single_name() -> None:
    # the model may read "Aria Barlow" where the document writes "Aria"
    assert surfacing_quote(LETTER, ("Aria Barlow",)) == "From: Aria & Jack Barlow"


def test_the_quote_is_a_line_of_the_document_not_a_rejoined_sentence() -> None:
    # the document's line is the quote: a wrap is not re-segmented by a guess
    text = "We came down to Mallowfield,\nJack drove us over."
    assert surfacing_quote(text, ("Mallowfield",)) == "We came down to Mallowfield,"
    assert surfacing_quote(text, ("Jack",)) == "Jack drove us over."


def test_page_markers_are_dropped_and_never_quoted() -> None:
    text = "The first page names nobody.\n— page 2 —\nMallowfield is where they lived."
    assert surfacing_quote(text, ("Mallowfield",)) == "Mallowfield is where they lived."


def test_an_inline_page_marker_never_reaches_the_quote() -> None:
    text = "We swam at — page 2 — Mallowfield."
    assert surfacing_quote(text, ("Mallowfield",)) == "We swam at Mallowfield."


def test_a_verified_hint_chooses_which_line_to_quote() -> None:
    text = "Jack was here.\nLater, Jack went home."
    assert surfacing_quote(text, ("Jack",), hint="later, JACK went home") == "Later, Jack went home."


def test_without_a_hint_the_first_naming_line_wins() -> None:
    text = "Jack was here.\nLater, Jack went home."
    assert surfacing_quote(text, ("Jack",)) == "Jack was here."


def test_a_paraphrased_hint_is_discarded_for_the_documents_own_line() -> None:
    # the model's note is not the document: the document's own line wins
    text = "DEAR FERN, we swam at Mallowfield."
    quote = surfacing_quote(text, ("Fern",), hint="the writer greets Fern warmly")
    assert quote == "DEAR FERN, we swam at Mallowfield."


def test_a_hint_for_another_subject_is_discarded() -> None:
    text = "Dear Fern.\nWe swam at Mallowfield."
    assert surfacing_quote(text, ("Mallowfield",), hint="Dear Fern") == "We swam at Mallowfield."


def test_a_name_the_document_does_not_contain_has_no_quote() -> None:
    assert surfacing_quote(LETTER, ("Ghost",)) == ""
    assert surfacing_quote("", ("Fern",)) == ""


def test_a_name_matches_whole_words_only() -> None:
    assert surfacing_quote("Arietta wrote to us.", ("Aria",)) == ""
    assert surfacing_quote("Arietta wrote to us.", ("Arietta",)) == "Arietta wrote to us."


def test_a_title_alone_is_not_the_subject() -> None:
    assert surfacing_quote("Mrs Hale called.", ("Mrs Quinn",)) == ""
    assert surfacing_quote("Mrs Quinn called.", ("Mrs Quinn",)) == "Mrs Quinn called."


def test_a_two_letter_name_is_searched() -> None:
    assert surfacing_quote("Ed drove us over.", ("Ed Barlow",)) == "Ed drove us over."


def test_a_single_letter_initial_is_not_searched_alone() -> None:
    assert surfacing_quote("E was here.", ("E Barlow",)) == ""
    assert surfacing_quote("E Barlow was here.", ("E Barlow",)) == "E Barlow was here."


def test_a_name_matches_without_its_diacritics() -> None:
    assert surfacing_quote("Ária wrote to us.", ("Aria",)) == "Ária wrote to us."
    assert surfacing_quote("Aria wrote to us.", ("Ária",)) == "Aria wrote to us."


def test_a_name_with_a_hyphen_matches_as_the_whole_name() -> None:
    assert surfacing_quote("Nora-Quinn wrote to us.", ("Nora-Quinn",)) == "Nora-Quinn wrote to us."


def test_the_first_line_naming_any_name_wins() -> None:
    text = "Jack was here.\nAria was there."
    assert surfacing_quote(text, ("Aria", "Jack")) == "Jack was here."


def test_a_suffix_is_not_the_subject() -> None:
    assert surfacing_quote("Jr was here.", ("Jack Barlow Jr",)) == ""
    assert surfacing_quote("Jack was here.", ("Jack Barlow Jr",)) == "Jack was here."
