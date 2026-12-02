"""The surfacing quote — the document's own sentence naming the subject."""

from __future__ import annotations

from pipeline.identify.surfacing import surfacing_quote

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


def test_the_sentence_that_names_the_subject_is_the_quote() -> None:
    assert surfacing_quote(LETTER, ("Nora",)) == "Nora drove us over, and Mrs Quinn asked after Lily."


def test_a_routing_header_counts_when_the_subject_is_named_only_there() -> None:
    assert surfacing_quote(LETTER, ("Aria",)) == "From: Aria & Jack Barlow"


def test_a_name_the_document_states_in_full_finds_its_single_name() -> None:
    # the model may read "Aria Barlow" where the document writes "Aria"
    assert surfacing_quote(LETTER, ("Aria Barlow",)) == "From: Aria & Jack Barlow"


def test_a_hard_wrapped_sentence_is_joined_before_it_is_quoted() -> None:
    text = "We came down to Mallowfield. Jack has\nbeen mending the clock."
    assert surfacing_quote(text, ("Jack",)) == "Jack has been mending the clock."


def test_a_wrap_after_a_comma_continues_before_a_capitalised_name() -> None:
    text = "We came down to Mallowfield,\nJack drove us over."
    assert surfacing_quote(text, ("Jack",)) == "We came down to Mallowfield, Jack drove us over."


def test_a_routing_header_and_salutation_are_units_without_a_blank_line() -> None:
    text = "From: Aria & Jack Barlow\nDear Meg,\nWe came down to Mallowfield."
    assert surfacing_quote(text, ("Aria",)) == "From: Aria & Jack Barlow"


def test_a_two_letter_name_is_searched() -> None:
    assert surfacing_quote("Ed drove us over.", ("Ed Barlow",)) == "Ed drove us over."


def test_an_inline_page_marker_never_reaches_the_quote() -> None:
    text = "We swam at — page 2 — Mallowfield."
    assert surfacing_quote(text, ("Mallowfield",)) == "We swam at Mallowfield."


def test_page_markers_are_dropped_and_never_quoted() -> None:
    text = "The first page names nobody.\n— page 2 —\nMallowfield is where they lived."
    assert surfacing_quote(text, ("Mallowfield",)) == "Mallowfield is where they lived."


def test_a_verified_hint_chooses_which_mention_to_quote() -> None:
    text = "Jack was here. Later, Jack went home."
    assert surfacing_quote(text, ("Jack",), hint="later, JACK went home") == "Later, Jack went home."


def test_a_paraphrased_hint_is_discarded_for_the_documents_own_line() -> None:
    # the model's note is not a sentence of the document: the text's own line wins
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
