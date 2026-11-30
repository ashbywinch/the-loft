"""The failing eval's evidence: the whole conversation, kept and reported.

A red eval is fixed from the run that failed — never re-run to see
(docs/testing-standards.md). That only works if the run carries what the model
actually read and said: the system and prompt, its own answer, the reasoning it
carried, and every tool call with its result.

The evidence is rendered by ``render_history`` — the same function the next
turn's prompt uses — so there is one rendering of a conversation, never a second
one that can drift from what the model saw. These are the deterministic checks
on that contract; the model never runs here.

"""

from __future__ import annotations

import json
from typing import Any

from pipeline.evals import eval_review
from tools.review import review_prompt
from tools.review_verdict import ReviewVerdict
from tools.trace_step import TraceStep
from tools.transcript import render_history

REVIEWER_TEXT = "I'm not sure who it was — but we visited an older relative in Mallowfield."


def _verdict() -> ReviewVerdict:
    """A finished turn as ``investigate`` returns it: the prompt it read (with
    the reviewer's words already rendered into it), its answer, and the steps
    that produced it."""
    return ReviewVerdict(
        relevant="true",
        confidence="think_so",
        note="the Mallowfield lead",
        question="Is the Mallowfield visit the same one?",
        raw='{"question": "Is the Mallowfield visit the same one?"}',
        prompt=f"Reviewer: Alex\n\n{render_history((_message(),))}",
        final_prompt=f"Reviewer: Alex\n\n{render_history((_message(),))}\n\nTool result (search_items): {{}}",
        trace=(
            TraceStep(model='{"tool": "search_items"}', reasoning="The reviewer named Mallowfield — look it up."),
            TraceStep(
                model='{"question": "Is the Mallowfield visit the same one?"}',
                reasoning="The visit matches the recorded story.",
                tool="search_items",
                args={"query": "Mallowfield"},
                result={"note": "1 item: the Mallowfield visit"},
            ),
        ),
    )


def _message() -> Any:
    from tools.records import Message

    return Message(role="user", text=REVIEWER_TEXT, when="")


def test_the_evidence_carries_the_prompt_the_answer_and_every_step() -> None:
    """The prompt the model read, its answer, each step's reasoning, and the
    tool call with its result — the four things needed to judge why it said
    what it said."""
    text = _verdict().evidence(system=review_prompt().system)
    assert "You are the family's genealogist" in text  # the exact system prompt
    assert "Tool result (search_items)" in text  # the exact prompt it read
    assert "The reviewer named Mallowfield — look it up." in text
    assert "The visit matches the recorded story." in text
    assert "1 item: the Mallowfield visit" in text  # the tool result, in the trace
    assert "[assistant] Is the Mallowfield visit the same one?" in text


def test_the_reviewer_s_words_are_rendered_once() -> None:
    """The evidence does not re-render the conversation: the reviewer's words
    arrive inside the prompt, and only the answer is rendered beside it. A
    second rendering is the drift this pins against."""
    assert _verdict().evidence().count(REVIEWER_TEXT) == 1


def test_a_turn_that_stated_no_reasoning_says_so() -> None:
    """A missing deliberation is visible as missing — the evidence never shows
    a blank where the model's reasoning should be."""
    verdict = ReviewVerdict(raw="{}", trace=(TraceStep(model="an answer", reasoning=""),))
    assert "[assistant reasoning] " in verdict.evidence()


def test_the_arc_and_caching_runs_carry_their_own_shape() -> None:
    """The arc's evidence is both turns (the defect it catches is the
    transition); the caching run's is the prompts in order."""
    arc = eval_review.ArcRun(t1=_verdict(), t2=_verdict())
    text = arc.transcript()
    assert text.index("turn 1:") < text.index("turn 2:")
    caching = eval_review.CachingRun(prompts=("first prompt", "first prompt + second"))
    assert caching.transcript().splitlines()[0] == "turn 1:"


def test_a_run_is_written_whole_for_the_artefact(tmp_path: Any) -> None:
    """The run log keeps the wire record AND the conversation, so the uploaded
    artefact answers what the model read and reasoned, not only what it
    returned."""
    import tests.test_evals as eval_tests

    verdict = _verdict()
    eval_tests.save_run(
        "the flow", {"flow": "the flow", "verdict": verdict.to_dict()}, verdict.evidence(), directory=tmp_path
    )
    written = json.loads((tmp_path / "the-flow.json").read_text(encoding="utf-8"))
    assert written["flow"] == "the flow"
    assert written["verdict"]["question"] == "Is the Mallowfield visit the same one?"
    assert "The visit matches the recorded story." in written["conversation"]
