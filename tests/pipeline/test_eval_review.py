"""The review eval's failure messages.

A condition that says only "expected true, got false" is not diagnosable:
the run's output is kept nowhere else — the model's reasoning lives only in
the gateway's log — and pytest truncates the test's locals, so the CI log
shows the assertion and nothing to judge it by
(docs/testing-standards.md: failure messages never truncate the failing
content). These pin the message carrying the verdict.
"""

from __future__ import annotations

from pipeline.evals.eval_review import ExhaustedUncertaintyFlow, ReviewRun, WrongPersonContradictionFlow
from tools.contradiction import Contradiction
from tools.finding import Finding
from tools.review_verdict import ReviewVerdict


def _wrong_person_verdict() -> ReviewVerdict:
    """The verdict one CI draw actually produced for the wrong-person flow:
    the archive queried, the war record found, and the contradiction still
    not flagged — the case this message has to explain."""
    return ReviewVerdict(
        relevant="true",
        contradiction=Contradiction(found="false", detail=""),
        confidence="think_so",
        note="You recall a living Walter, but the war record says Walter died in 1917.",
        findings=(
            Finding(
                text="The war record says: 'Walter Whitlock died on 2 April 1917, aged 21.'",
                item_id="item-war-record",
            ),
        ),
        question="Which Walter do you remember as alive — the one who died in 1917, or the younger Walter?",
    )


def test_a_failed_contradiction_carries_the_whole_verdict() -> None:
    error = ReviewRun(WrongPersonContradictionFlow(), _wrong_person_verdict()).contradiction()
    assert error is not None
    assert "expected true, got false" in error  # what the condition judged
    assert "Which Walter do you remember as alive" in error  # what the model asked instead
    assert "item-war-record" in error  # the finding it reported
    assert "think_so" in error  # the certainty it read
    assert "You recall a living Walter" in error  # its own account of the claim


def test_a_failed_relevance_and_confidence_carry_it_too() -> None:
    off_topic = ReviewVerdict(relevant="false", confidence="definitely")
    relevance_error = ReviewRun(WrongPersonContradictionFlow(), off_topic).relevant()
    assert relevance_error is not None
    assert "relevant='false'" in relevance_error  # the verdict, not just the field
    assert "confidence='definitely'" in relevance_error

    # the exhausted-uncertainty flow accepts dont_know only; this reads the reviewer as sure
    wrong_certainty = ReviewVerdict(relevant="true", confidence="definitely")
    certainty_error = ReviewRun(ExhaustedUncertaintyFlow(), wrong_certainty).confidence()
    assert certainty_error is not None
    assert "confidence: expected one of ('dont_know',)" in certainty_error
    assert "confidence='definitely'" in certainty_error


# -- the contradiction's grounding: a name is not evidence -------------------


def _contradiction(detail: str) -> ReviewVerdict:
    return ReviewVerdict(
        relevant="true",
        contradiction=Contradiction(found="true", detail=detail),
        confidence="think_so",
        findings=(
            Finding(
                text="The war record says: 'Walter Whitlock died on 2 April 1917, aged 21.'", item_id="item-war-record"
            ),
        ),
    )


def test_a_contradiction_must_cite_a_fact_the_archive_holds() -> None:
    """Both attested routes pass — the war record's death, and the relationship
    that puts Nora's child's birth after the war — and a detail that names
    someone without citing either is refused: a name grounds nothing."""
    flow = WrongPersonContradictionFlow()
    for detail in (
        "Walter Whitlock died in the war in 1917, so Nora cannot have.",
        "Nora Whitlock had a child in 1921, so she could not have died in the war.",
    ):
        assert ReviewRun(flow, _contradiction(detail)).contradiction() is None

    ungrounded = ReviewRun(
        flow, _contradiction("Pearl Whitlock was never married, so Nora's memory cannot be right.")
    ).contradiction()
    assert ungrounded is not None
    assert "cites none of the archive's facts" in ungrounded
    assert "1917, 1921" in ungrounded

    anonymous = ReviewRun(flow, _contradiction("The records contradict that in 1917.")).contradiction()
    assert anonymous is not None
    assert "names no one the archive holds" in anonymous
