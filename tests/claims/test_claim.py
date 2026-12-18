"""The claim's phase machine — identity → disposition → population → closed,
and the one rule: a question already answered is never asked again."""

from __future__ import annotations

import pytest

from loft.records.decision_basis import DecisionBasis
from loft.review import Assertion, Claim, Detail, Disposition, EntityRef, Evidence, Identification


def _basis(text: str) -> DecisionBasis:
    return DecisionBasis(text=text, by="Aria", when="2026-12-02")


def _claim(
    *,
    assertion: Assertion | None = None,
    source: Evidence | None = None,
) -> Claim:
    """One document's existence claim about Jack Barlow, at identity."""
    return Claim(
        id="doc-1:person:p-jack",
        assertion=assertion
        or Assertion(kind="existence", subject=EntityRef(kind="person", id="p-jack", name="Jack Barlow")),
        source=source or Evidence(kind="document", item_id="doc-1", quote="Jack Barlow drove us over."),
    )


def test_the_walk_asks_each_phase_once_in_order() -> None:
    claim = _claim()
    assert claim.phase == "identity"
    assert claim.next_question() == "Who is Jack Barlow?"

    claim = claim.answered(Identification(kind="resolved", record_id="p-jack"))
    assert claim.phase == "disposition"
    assert claim.next_question() == ("Should Jack Barlow be recorded? The document says: “Jack Barlow drove us over.”")

    claim = claim.decided(Disposition(decision="attested"))
    assert claim.phase == "population"
    assert claim.next_question() == "What do you remember about Jack Barlow?"

    claim = claim.populated((Detail(text="He fixed clocks.", by="Aria", when="2026-12-02"),))
    assert claim.phase == "closed"
    assert claim.next_question() is None


def test_a_claim_left_for_later_closes_without_a_population_question() -> None:
    claim = _claim().answered(Identification(kind="unresolved")).decided(Disposition(decision="pending"))
    assert claim.phase == "closed"
    assert claim.details == ()
    assert claim.next_question() is None


def test_an_excluded_claim_closes_without_a_population_question() -> None:
    claim = _claim().answered(Identification(kind="unresolved")).decided(Disposition(decision="excluded"))
    assert claim.phase == "closed"
    assert claim.next_question() is None


def test_a_guess_carries_the_familys_words_and_still_populates() -> None:
    claim = _claim().answered(Identification(kind="unresolved"))
    claim = claim.decided(Disposition(decision="estimated", basis=_basis("he was the clockmaker")))
    assert claim.phase == "population"


def test_the_identity_and_disposition_questions_are_never_reasked() -> None:
    claim = _claim().answered(Identification(kind="described", description="my grandfather"))
    assert "Who is" not in (claim.next_question() or "")
    claim = claim.decided(Disposition(decision="attested"))
    assert "Should" not in (claim.next_question() or "")


def test_a_place_asks_what_it_is_not_who() -> None:
    claim = _claim(
        assertion=Assertion(kind="existence", subject=EntityRef(kind="place", id="pl-mallowfield", name="Mallowfield"))
    )
    assert claim.next_question() == "What is Mallowfield?"


def test_a_claim_without_a_quote_asks_plainly_rather_than_faking_evidence() -> None:
    claim = _claim(source=Evidence(kind="document", item_id="doc-1", quote=""))
    claim = claim.answered(Identification(kind="unresolved"))
    assert claim.next_question() == "Should Jack Barlow be recorded?"


def test_the_familys_own_words_are_the_evidence_for_what_they_raise() -> None:
    claim = _claim(source=Evidence(kind="family", item_id=None, quote="my cousin Pearl"))
    claim = claim.answered(Identification(kind="described", description="my cousin Pearl"))
    assert claim.next_question() == "Should Jack Barlow be recorded? You said: “my cousin Pearl”"


def test_a_phase_cannot_skip_its_answer() -> None:
    claim = _claim()
    with pytest.raises(ValueError, match="disposition question"):
        claim.decided(Disposition(decision="attested"))
    answered = claim.answered(Identification(kind="unresolved"))
    with pytest.raises(ValueError, match="identity question"):
        answered.answered(Identification(kind="unresolved"))


def test_the_phase_is_the_answers_not_a_separate_field() -> None:
    claim = _claim()
    assert claim.phase == "identity"
    answered = claim.answered(Identification(kind="unresolved"))
    assert answered.phase == "disposition"
    decided = answered.decided(Disposition(decision="attested"))
    assert decided.phase == "population"
    assert decided.populated(()).phase == "closed"


def test_a_claim_cannot_carry_answers_whose_earlier_phase_is_missing() -> None:
    base = _claim()
    with pytest.raises(ValueError, match="disposition needs its identity"):
        Claim(
            id=base.id,
            assertion=base.assertion,
            source=base.source,
            disposition=Disposition(decision="pending"),
        )
    with pytest.raises(ValueError, match="details need its disposition"):
        Claim(id=base.id, assertion=base.assertion, source=base.source, details=())
    excluded = Disposition(decision="excluded")
    with pytest.raises(ValueError, match="only a recorded claim carries details"):
        Claim(
            id=base.id,
            assertion=base.assertion,
            source=base.source,
            identification=Identification(kind="unresolved"),
            disposition=excluded,
            details=(Detail(text="He fixed clocks.", by="Aria", when="2026-12-02"),),
        )


def test_a_pre_answered_claim_starts_at_the_phase_its_answers_reached() -> None:
    # INGEST-PLAN slice 2: the family's own first-hand words answer both phases
    claim = _claim().answered(Identification(kind="described", description="my grandfather"))
    claim = claim.decided(Disposition(decision="attested"))
    assert claim.next_question() == "What do you remember about Jack Barlow?"


def test_a_claim_round_trips_through_its_wire() -> None:
    claim = (
        _claim()
        .answered(Identification(kind="resolved", record_id="p-jack"))
        .decided(Disposition(decision="estimated", basis=_basis("he fixed clocks")))
    )
    wire = claim.to_dict()
    assert wire["questions"]["identity"] == "Who is Jack Barlow?"
    assert Claim.from_dict(wire) == claim
