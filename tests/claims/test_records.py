"""The claim model's closed vocabularies and wire records."""

from __future__ import annotations

import pytest

from loft.records.decision_basis import DecisionBasis
from loft.review import Assertion, Detail, Disposition, EntityRef, Evidence, Identification


def test_an_entity_reference_is_a_kind_an_id_and_a_name() -> None:
    ref = EntityRef(kind="person", id="p-jack", name="Jack Barlow")
    assert EntityRef.from_dict(ref.to_dict()) == ref
    with pytest.raises(ValueError, match="unknown entity kind"):
        EntityRef.from_dict({"kind": "ghost", "id": "p-jack", "name": "Jack"})
    with pytest.raises(ValueError, match="invalid entity id"):
        EntityRef(kind="person", id="Jack Barlow", name="Jack Barlow")
    with pytest.raises(ValueError, match="needs its name"):
        EntityRef(kind="person", id="p-jack", name=" ")


def test_an_existence_claim_asserts_only_its_subject() -> None:
    subject = EntityRef(kind="person", id="p-jack", name="Jack")
    assert Assertion(kind="existence", subject=subject).subject == subject
    with pytest.raises(ValueError, match="needs its subject"):
        Assertion(kind="existence")
    with pytest.raises(ValueError, match="nothing more"):
        Assertion(kind="existence", subject=subject, predicate="was a clockmaker")


def test_a_fact_needs_its_subject_and_predicate() -> None:
    subject = EntityRef(kind="person", id="p-jack", name="Jack")
    with pytest.raises(ValueError, match="subject and its predicate"):
        Assertion(kind="fact", subject=subject)
    assertion = Assertion(kind="fact", subject=subject, predicate="was a clockmaker")
    assert Assertion.from_dict(assertion.to_dict()) == assertion


def test_a_relation_names_the_entities_it_relates() -> None:
    jack = EntityRef(kind="person", id="p-jack", name="Jack")
    nora = EntityRef(kind="person", id="p-nora", name="Nora")
    with pytest.raises(ValueError, match="entities it relates"):
        Assertion(kind="relation", subject=jack, predicate="was married to")
    assertion = Assertion(kind="relation", subject=jack, predicate="was married to", objects=(nora,))
    assert Assertion.from_dict(assertion.to_dict()) == assertion


def test_document_evidence_names_its_item_and_the_family_s_words_are_theirs() -> None:
    document = Evidence(kind="document", item_id="doc-1", quote="Jack drove us over.")
    assert Evidence.from_dict(document.to_dict()) == document
    with pytest.raises(ValueError, match="names its item"):
        Evidence(kind="document", item_id=None, quote="Jack drove us over.")
    family = Evidence(kind="family", item_id=None, quote="my cousin Pearl")
    assert Evidence.from_dict(family.to_dict()) == family
    with pytest.raises(ValueError, match="their words"):
        Evidence(kind="family", item_id=None, quote=" ")
    with pytest.raises(ValueError, match="not a document"):
        Evidence(kind="family", item_id="doc-1", quote="my cousin Pearl")


def test_an_identification_answers_one_way_only() -> None:
    resolved = Identification(kind="resolved", record_id="p-jack")
    described = Identification(kind="described", description="my grandfather")
    unresolved = Identification(kind="unresolved")
    for answer in (resolved, described, unresolved):
        assert Identification.from_dict(answer.to_dict()) == answer
    with pytest.raises(ValueError, match="names its record"):
        Identification(kind="resolved")
    with pytest.raises(ValueError, match="carries the family's words"):
        Identification(kind="described")
    with pytest.raises(ValueError, match="answers neither"):
        Identification(kind="unresolved", description="maybe")


def test_a_guess_without_the_family_s_words_is_not_a_guess() -> None:
    with pytest.raises(ValueError, match="family's own words"):
        Disposition(decision="estimated")
    with pytest.raises(ValueError, match="family's own words"):
        Disposition(decision="estimated", basis=DecisionBasis(text=" ", by="Aria", when="2026-12-02"))
    guess = Disposition(decision="estimated", basis=DecisionBasis(text="he fixed clocks", by="Aria", when="2026-12-02"))
    assert Disposition.from_dict(guess.to_dict()) == guess
    assert not Disposition(decision="pending").records_the_subject()


def test_a_detail_is_attributed_and_dated() -> None:
    detail = Detail(text="He fixed clocks.", by="Aria", when="2026-12-02")
    assert Detail.from_dict(detail.to_dict()) == detail
    with pytest.raises(ValueError, match="family's words"):
        Detail(text=" ", by="Aria", when="2026-12-02")
    with pytest.raises(ValueError, match="who remembered"):
        Detail(text="He fixed clocks.", by=" ", when="2026-12-02")
    with pytest.raises(ValueError, match="day it was told"):
        Detail(text="He fixed clocks.", by="Aria", when=" ")
