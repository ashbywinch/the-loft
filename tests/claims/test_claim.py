"""The claim's phase machine — identity → disposition → population → closed,
and the one rule: a question already answered is never asked again."""

from __future__ import annotations

import pytest

from tools.claims import Assertion, Claim, Detail, Disposition, EntityRef, Evidence, Identification
from tools.claims.claim import ClaimPhase
from tools.decision_basis import DecisionBasis


def _basis(text: str) -> DecisionBasis:
    return DecisionBasis(text=text, by="Aria", when="2026-12-02")


def _claim(
    *,
    assertion: Assertion | None = None,
    source: Evidence | None = None,
    phase: ClaimPhase = "identity",
    identification: Identification | None = None,
    disposition: Disposition | None = None,
) -> Claim:
    """One document's existence claim about Jack Barlow, at identity unless
    the test states its answers."""
    return Claim(
        id="doc-1:person:p-jack",
        assertion=assertion
        or Assertion(kind="existence", subject=EntityRef(kind="person", id="p-jack", name="Jack Barlow")),
        source=source or Evidence(kind="document", item_id="doc-1", quote="Jack Barlow drove us over."),
        phase=phase,
        identification=identification,
        disposition=disposition,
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


def test_a_phase_cannot_claim_answers_it_does_not_have() -> None:
    with pytest.raises(ValueError, match="carries answers"):
        _claim(identification=Identification(kind="unresolved"))
    with pytest.raises(ValueError, match="without its identity answer"):
        _claim(phase="disposition")
    with pytest.raises(ValueError, match="without its identity answer"):
        _claim(phase="disposition", disposition=Disposition(decision="attested"))
    with pytest.raises(ValueError, match="closed without its answers"):
        _claim(phase="closed")


def test_a_claim_round_trips_through_its_wire() -> None:
    claim = (
        _claim()
        .answered(Identification(kind="resolved", record_id="p-jack"))
        .decided(Disposition(decision="estimated", basis=_basis("he fixed clocks")))
    )
    wire = claim.to_dict()
    assert wire["questions"]["identity"] == "Who is Jack Barlow?"
    assert Claim.from_dict(wire) == claim
