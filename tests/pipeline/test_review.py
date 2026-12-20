"""Tests for the import-review investigation: the review never
invents relationships — the model may dig into the reviewer's statement
with the read-only archive tools, then return the verdict; the reviewer's
own words are recorded verbatim or nothing is.
"""

from __future__ import annotations

import json
import logging
from typing import Any, override

import pytest

from loft.archive.memory import ElicitationError
from loft.pipeline.model.ai_client import AIClientError
from loft.pipeline.review import (
    Contradiction,
    Finding,
    ItemHit,
    ItemSearch,
    PersonHit,
    PersonIdArgs,
    PersonSummary,
    ReviewVerdict,
    SearchQueryArgs,
    ToolError,
    ToolNote,
    ToolResult,
    TraceStep,
    facts_ledger,
    investigate,
    render_history,
    review_message,
    review_prompt,
    run_tool,
    steer_message,
)
from loft.records.records import Message, Person, ReviewContext

PEOPLE: list[dict[str, Any]] = [
    {"id": "p-quentin", "name": "Quentin Whitlock", "relation": "brother of Pearl Whitlock"},
    {"id": "p-pearl", "name": "Pearl Whitlock"},
    {"id": "p-nora", "name": "Nora Whitlock"},
    {"id": "p-walter", "name": "Walter Whitlock", "dod": {"date": "1916-09-15", "precision": "exact"}},
]
PLACES: list[dict[str, Any]] = []
THEMES: list[dict[str, Any]] = []
ITEMS: list[dict[str, Any]] = [
    {
        "id": "item-war-record",
        "title": "The war record",
        "type": "document",
        "story": "Walter Whitlock died on 15 September 1916, aged 21 — the Commonwealth war record.",
    }
]
RELATIONSHIPS: list[dict[str, Any]] = [
    {"a": "p-walter", "b": "p-nora", "kind": "sibling", "label_a": "sibling", "label_b": "sibling"}
]


def make_facts() -> ReviewContext:
    return ReviewContext(
        people=tuple(Person.from_dict(p) for p in PEOPLE),
        items=tuple(ITEMS),
        relationships=tuple(RELATIONSHIPS),
    )


def _person() -> Person:
    return Person.from_dict({"id": "p-quentin", "name": "Quentin Whitlock", "relation": "brother of Pearl Whitlock"})


def _item_hits(result: ToolResult) -> list[ItemHit]:
    """The item hits of a tool's list result — a test asserting on them
    asserts the tool answered with hits, never the note or the error a tool
    answers with when nothing matched."""
    assert isinstance(result, list), f"the tool did not answer with hits: {result!r}"
    hits: list[ItemHit] = []
    for hit in result:
        assert isinstance(hit, ItemHit), f"not an item hit: {hit!r}"
        hits.append(hit)
    return hits


class FakeClient:
    """Satisfies the ChatClient protocol — one scripted response queue."""

    # a double that reports deliberation, like the real client: the redraw only
    # sees a draw without any when a test says so
    last_reasoning = "scripted deliberation"

    def __init__(self, responses: list[str]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, str]] = []

    def chat(self, system: str, user: str, *, reasoning: bool = False) -> str:  # noqa: ARG002 — the signature mirrors AIClient.chat so a protocol change fails here
        self.calls.append((system, user))
        return self.responses.pop(0)


VERDICT = {
    "relevant": "true",
    "contradiction": {"found": "false", "detail": ""},
    "confidence": "think_so",
    "note": "Grandma used to say so.",
}


class DeliberatingClient(FakeClient):
    """A client that reports deliberation, like AIClient, so the redraw is
    observable: the first draw carries none."""

    def __init__(self, responses: list[str], deliberations: list[str]) -> None:
        super().__init__(responses)
        self._deliberations = deliberations
        self.last_reasoning = ""

    @override
    def chat(self, system: str, user: str, *, reasoning: bool = False) -> str:
        answer = super().chat(system, user, reasoning=reasoning)
        self.last_reasoning = self._deliberations.pop(0)
        return answer


def test_a_draw_without_deliberation_is_drawn_again(caplog: pytest.LogCaptureFixture) -> None:
    """The provider answers some draws with no deliberation. A judgement made
    without it is thinner than the one asked for, so the draw is replaced —
    same prompt, fresh sample — and the second answer is the one used."""
    client = DeliberatingClient(
        [
            '{"relevant": false, "contradiction": {"found": false, "detail": ""}, "confidence": "dont_know"}',
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "Grandma used to say so.", "findings": []}',
        ],
        deliberations=["", "the war record says he died"],
    )
    with caplog.at_level(logging.WARNING, logger="loft.pipeline.review.investigation"):
        result = investigate(client, text="Grandma used to say so.", person=_person(), who="Alex", facts=make_facts())
    assert result.relevant == "true"
    assert len(client.calls) == 2  # the reasoning-less draw was replaced
    assert "answered without its deliberation" in caplog.text


def test_a_client_without_deliberation_is_not_drawn_again(caplog: pytest.LogCaptureFixture) -> None:
    class SurfaceClient:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        def chat(self, system: str, user: str, *, reasoning: bool = False) -> str:  # noqa: ARG002 — mirrors AIClient.chat
            self.calls.append((system, user))
            return (
                '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
                '"confidence": "think_so", "note": "Grandma used to say so.", "findings": []}'
            )

    client: Any = SurfaceClient()
    with caplog.at_level(logging.WARNING, logger="loft.pipeline.review.investigation"):
        result = investigate(client, text="Grandma used to say so.", person=_person(), who="Alex", facts=make_facts())
    assert result.relevant == "true"
    assert len(client.calls) == 1
    assert "reports no deliberation" in caplog.text


def test_on_topic_answer_is_relevant() -> None:
    client = FakeClient(
        [
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "Grandma used to say so.", "findings": []}'
        ]
    )
    result = investigate(client, text="Grandma used to say so.", person=_person(), who="Alex", facts=make_facts())
    assert result.relevant == "true"
    assert result.contradiction.found == "false"
    assert len(client.calls) == 1  # no digging needed — a direct verdict
    # the prompt must name the exact claim and carry the attested facts
    assert "Quentin Whitlock" in client.calls[0][1]
    assert "brother of Pearl" in client.calls[0][1]
    assert "Walter Whitlock" in client.calls[0][1]  # the known family is in the prompt


def test_off_topic_answer_is_flagged_not_recorded() -> None:
    client = FakeClient(
        [
            '{"relevant": false, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "unclear", "note": "the house on Victoria Avenue", "findings": []}'
        ]
    )
    result = investigate(
        client,
        text="Quentin was definitely in that house at the time.",
        person=_person(),
        who="Alex",
        facts=make_facts(),
    )
    assert result.relevant == "false"
    assert "house" in result.note


def test_facts_ledger_deduplicates_and_sits_last() -> None:
    """After each tool call a "Facts already gathered" ledger is appended
    LAST in the prompt: deduplicated per (tool, args), last value wins —
    the model consults what it has instead of re-deriving it or debating
    further queries (the analysis-paralysis fix)."""
    client = FakeClient(
        [
            '{"tool": "relationships", "args": {"id": "p-quentin"}}',
            '{"tool": "relationships", "args": {"id": "p-quentin"}}',
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "The visit.", "findings": [], '
            '"question": "Did she tell you personally?"}',
        ]
    )
    result = investigate(client, text="I think we visited him once.", person=_person(), who="Alex", facts=make_facts())
    assert result.relevant == "true"
    final_user = client.calls[2][1]
    assert final_user.count("Facts already gathered (deduplicated") == 2  # appended after every tool call
    # the FINAL ledger block sits at the very end and holds the repeated
    # call exactly once — deduplicated, last value wins
    ledger = final_user[final_user.rfind("Facts already gathered (deduplicated") :]
    assert ledger.count('relationships({"id": "p-quentin"})') == 1  # the repeated call appears once in the final ledger
    assert "No more tool calls" not in final_user  # never hit the tool-call cap
    # the ledger boundary is in the descriptor: an index, not a new
    # evidence class — a document the tools surfaced is still a finding
    user_flat = " ".join(client.calls[0][1].split())
    assert "only an INDEX of the tool results" in user_flat
    assert "a document the tools surfaced is STILL a finding to report even when the ledger lists it" in user_flat
    assert "relationship/person lines in it are not evidence" in user_flat


def test_ledger_survives_unserializable_tool_results() -> None:
    """A tool result that json cannot serialize must not crash the
    investigation — the ledger falls back to the repr."""

    class Exotic:
        name = "not-json"

    ledger = facts_ledger((TraceStep(model="", reasoning="", tool="attested", args={"id": "p-x"}, result=Exotic()),))
    assert 'attested({"id": "p-x"})' in ledger
    assert "Exotic" in ledger  # the repr carried the payload — no crash, no json failure


def test_the_question_schema_speaks_to_the_family_never_the_system() -> None:
    """The prompt carries the family-voice rule as an aim — the family never
    meets the system behind the answer, and their own words come back to them —
    a prompt-contract pin so a regression in the voice instruction fails here,
    deterministically."""
    client = FakeClient(
        [
            '{"relevant": false, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "unclear", "note": "the garden", "findings": [], "question": "Fine."}'
        ]
    )
    investigate(client, text="We visited that house every summer.", person=_person(), who="Alex", facts=make_facts())
    system = client.calls[0][0]
    assert "never meet the system behind the answer" in system
    assert "use theirs back" in system


def test_contradiction_with_the_attested_facts_is_flagged() -> None:
    """The wrong-person-for-the-attested-event shape: the reviewer
    names the wrong person for an attested event — the check must surface
    the attested fact so the chat can resolve it before confirming."""
    client = FakeClient(
        [
            '{"relevant": true, "contradiction": {"found": true, '
            '"detail": "the war record attests Walter Whitlock died on 15 September 1916"}, '
            '"confidence": "definitely", "note": "the reviewer said it was someone else", "findings": []}'
        ]
    )
    result = investigate(
        client,
        text="It was Nora who died in the war, I remember that clearly.",
        person=_person(),
        who="Alex",
        facts=make_facts(),
    )
    assert result.relevant == "true"
    assert result.contradiction.found == "true"
    assert "Walter Whitlock" in result.contradiction.detail


def test_the_model_can_dig_with_the_tools_and_reports_findings() -> None:
    """The digging conversation: the statement carries a lead; the model calls the read-only tools, the
    harness executes them, and the verdict carries the findings."""
    client = FakeClient(
        [
            '{"tool": "search_people", "args": {"query": "Walter"}}',
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "the reviewer is half-remembering the right thing", '
            '"findings": ["one of Nora\'s siblings, Walter, died in the war — the archive has his record"]}',
        ]
    )
    result = investigate(
        client,
        text="Not sure. One of Nora's siblings died in the war, I think.",
        person=_person(),
        who="Alex",
        facts=make_facts(),
    )
    assert len(client.calls) == 2  # the tool call, then the verdict
    assert "Tool result (search_people)" in client.calls[1][1]  # the result was fed back
    assert result.findings == (
        Finding(text="one of Nora's siblings, Walter, died in the war — the archive has his record"),
    )


def test_the_tools_are_read_only() -> None:
    """The harness only looks things up — a write-shaped tool call is an
    unknown-tool error, never an effect."""
    assert investigate.__doc__  # the docstring pins the read-only contract
    # an unknown tool returns an error from the harness, and the loop continues
    client = FakeClient(
        [
            '{"tool": "delete_person", "args": {"id": "p-walter"}}',
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "fine", "findings": []}',
        ]
    )
    investigate(client, text="I think so.", person=_person(), who="Alex", facts=make_facts())
    assert "unknown tool" in client.calls[1][1]  # the harness refused, the loop continued


def test_the_model_never_derives_relationships() -> None:
    # the answer mentions a kinship the reviewer never stated — the check
    # must return the verdict, never a resolved term
    client = FakeClient(
        [
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "the reviewer words are recorded verbatim", "findings": []}'
        ]
    )
    result = investigate(client, text="He was her brother, I think.", person=_person(), who="Alex", facts=make_facts())
    assert "term" not in result.extra
    assert result.relevant == "true"


def test_model_that_never_concludes_fails_loudly() -> None:
    # four digs, then the forced-conclusion nudge, then two invalid verdicts —
    # the model never produces a valid one, so the loop fails loudly
    client = FakeClient(
        [
            '{"tool": "search_people", "args": {"query": "x"}}',
            '{"tool": "search_people", "args": {"query": "y"}}',
            '{"tool": "search_people", "args": {"query": "z"}}',
            '{"tool": "search_people", "args": {"query": "w"}}',
            '{"verdict": "no_contradiction", "reasoning": "wrong shape"}',
            '{"verdict": "no_contradiction", "reasoning": "wrong shape"}',
            '{"verdict": "no_contradiction", "reasoning": "wrong shape"}',
            '{"verdict": "no_contradiction", "reasoning": "wrong shape"}',
            '{"verdict": "no_contradiction", "reasoning": "wrong shape"}',
        ]
    )
    with pytest.raises(ElicitationError, match="investigation did not conclude"):
        investigate(client, text="I think so.", person=_person(), who="Alex", facts=make_facts())
    assert len(client.calls) == 9  # the digs, the nudge, the redo prompts — then the loud failure


def test_empty_text_fails_loudly() -> None:
    with pytest.raises(ElicitationError, match="no answer given"):
        investigate(FakeClient([]), text="  ", person=_person(), who="Alex", facts=make_facts())


def test_a_client_error_fails_with_the_shared_investigation_prefix() -> None:
    class FailingClient(FakeClient):
        @override
        def chat(self, system: str, user: str, *, reasoning: bool = False) -> str:  # noqa: ARG002 — mirrors AIClient.chat
            raise AIClientError("boom")

    with pytest.raises(ElicitationError, match="investigation failed: boom"):
        investigate(FailingClient([]), text="I think so.", person=_person(), who="Alex", facts=make_facts())


def test_the_model_sees_the_whole_conversation_including_its_own_reasoning() -> None:
    """The flow sees an answer that re-answers an earlier question: the
    model cannot see the history otherwise; — the history (the family's
    words AND the assistant's previous reasoning, verbatim) is part of every
    investigation."""
    client = FakeClient(
        [
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "dont_know", '
            '"note": "the reviewer is re-answering the earlier question", "findings": [], "question": ""}'
        ]
    )
    history = (
        Message(
            role="assistant",
            text="Did Mum tell you that personally?",
            when="2026-08-09",
            thinking='{"relevant": true, "confidence": "think_so"}',
        ),
        Message(role="user", text="No, I don't remember.", when="2026-08-09"),
    )
    result = investigate(
        client,
        text="I've no idea whether she is or not",
        person=_person(),
        who="Alex",
        facts=make_facts(),
        history=history,
    )
    assert result.relevant == "true"
    prompt = client.calls[0][1]
    assert "Did Mum tell you that personally?" in prompt  # the assistant's own earlier speech
    assert '"relevant": true, "confidence": "think_so"' in prompt  # its earlier reasoning, verbatim
    assert "I've no idea whether she is or not" in prompt  # the latest statement
    assert "re-answering an EARLIER question" in prompt  # the arc is flagged


def test_the_prompt_names_the_reviewer_once_and_marks_the_answer_under_review() -> None:
    """One vocabulary for the speaker: the prompt calls them the reviewer and says
    their lines are the [family] ones, so the model never has to ask who spoke.
    And the answer under review is named — the LAST [family] line — so a turn
    after history answers the new line, not the first one."""
    client = FakeClient(
        [
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "dont_know", "note": "fine", "findings": [], "question": ""}'
        ]
    )
    investigate(client, text="they were cousins, I think", person=_person(), who="Alex", facts=make_facts())
    prompt = client.calls[0][1]
    assert (
        "Reviewer: Alex — the family member answering; every line of theirs in the conversation is labelled [family]."
        in prompt
    )
    assert "The answer under review is the LAST [family] line" in prompt
    assert "[family] they were cousins, I think" in prompt


def test_the_history_goes_back_verbatim_byte_for_byte() -> None:
    """The rendered history is the messages unmodified — quotes, apostrophes, unicode — so the
    model's prompt-cache can reuse the stable prefix."""
    history = (
        Message(role="user", text="I said: \"hello\" — it's exact, with 'quotes' and a café.", when="2026-08-09"),
        Message(
            role="assistant",
            text="Did Mum tell you?",
            when="2026-08-09",
            thinking='{"relevant": true, "note": "exact & verbatim \\"quotes\\""}',
        ),
    )
    rendered = render_history(history)
    assert "[family] I said: \"hello\" — it's exact, with 'quotes' and a café." in rendered
    assert '[assistant reasoning] {"relevant": true, "note": "exact & verbatim \\"quotes\\""}' in rendered
    assert "[assistant] Did Mum tell you?" in rendered

    # the same bytes reach the model's prompt
    client = FakeClient(
        [
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "dont_know", "note": "fine", "findings": [], "question": ""}'
        ]
    )
    investigate(client, text="next", person=_person(), who="Alex", facts=make_facts(), history=history)
    prompt = client.calls[0][1]
    assert "[family] I said: \"hello\" — it's exact, with 'quotes' and a café." in prompt
    assert '[assistant reasoning] {"relevant": true, "note": "exact & verbatim \\"quotes\\""}' in prompt


def test_the_prompt_states_the_persona_aim_rather_than_forbidding_words() -> None:
    """The family's language is the assistant's language: it follows their lead
    and is told never to show the system behind the answer — not handed a list of
    words it may not say (PRD R1: understanding over plain-language purism)."""
    system = review_prompt().system
    assert "use theirs back" in system
    assert "never meet the system behind the answer" in system
    assert 'no "the import"' not in system


def test_the_previous_prompt_is_the_current_prompts_prefix() -> None:
    """The caching property: the conversation renders uniformly and
    sits last, so the previous prompt's exact text is the current prompt's
    prefix — the model's prompt-cache reuses the whole thing."""
    client = FakeClient(
        [
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "first", "findings": [], "question": ""}',
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "second", "findings": [], "question": ""}',
        ]
    )
    investigate(client, text="first", person=_person(), who="Alex", facts=make_facts(), history=())
    first_prompt = client.calls[0][1]

    history = (
        Message(role="user", text="first", when=""),
        Message(role="assistant", text="Did Mum tell you?", when="", thinking='{"relevant": true}'),
    )
    investigate(client, text="second", person=_person(), who="Alex", facts=make_facts(), history=history)
    second_prompt = client.calls[1][1]

    assert second_prompt.startswith(first_prompt)


def test_the_tool_calls_are_logged_in_the_trace_and_fed_back() -> None:
    """Nothing is lost: the tool calls and their deterministic results are part of the
    model's reasoning, logged verbatim in the trace, and the next
    investigation sees them in its history)."""
    client = FakeClient(
        [
            '{"tool": "search_people", "args": {"query": "Walter"}}',
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "fine", "findings": [], "question": ""}',
        ]
    )
    result = investigate(client, text="Walter died in the war", person=_person(), who="Alex", facts=make_facts())
    trace = result.trace
    assert len(trace) == 2
    assert trace[0].tool == "search_people"
    assert trace[0].result  # the deterministic harness output
    assert trace[1].model  # the final verdict's raw output

    # the next investigation sees the previous trace in its history
    history = (
        Message(role="user", text="Walter died in the war", when=""),
        Message(
            role="assistant",
            text="The documents show: ...",
            when="",
            thinking=json.dumps([step.to_dict() for step in trace]),
        ),
    )
    client2 = FakeClient(
        [
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "fine", "findings": [], "question": ""}'
        ]
    )
    investigate(client2, text="next", person=_person(), who="Alex", facts=make_facts(), history=history)
    assert '"tool": "search_people"' in client2.calls[0][1]  # the tool call is in the model's history


def test_the_off_topic_steer_names_the_topic_never_the_reasoning() -> None:
    """The steer is the genealogist's return to the claim — it names
    the topic the answer was about (the note, when it is the topic) and
    never the model's internal reasoning. The reasoning-shaped note would
    read as nonsense; the eval's persona guard catches it at the write
    seam."""
    person = Person(id="p-pearl", name="Pearl Whitlock", relation="cousin of Quentin Whitlock")
    steer = steer_message(person, "the house on Victoria Avenue")
    assert "That's about the house on Victoria Avenue" in steer
    assert "Pearl Whitlock" in steer
    assert "does that fit what you remember" in steer
    # the empty-note fallback is a plain redirect — nothing internal leaks
    fallback = steer_message(person, "")
    assert "something else" in fallback
    assert "reviewer" not in fallback


def test_the_attested_tool_returns_the_sentence_that_mentions_the_person() -> None:
    """The attested tool returns the sentences that MENTION the person — the quotable
    attestation — never the document's opening. The model can only quote
    what the tools surface, so the relevant part must be what they surface."""
    facts = make_facts()
    # the item's mention sits AFTER a long opening — the first 300 chars
    # would never reach it
    long_item = {
        "id": "doc-1916-letter",
        "title": "Walter Whitlock's letter, Sep 1916",
        "story": (
            "The battalion rested at the camp all week and the weather has been fine. "
            "The mail caught up with us on Tuesday. "
            "I must tell you that Walter Whitlock was killed in the bombardment on the fifteenth."
        ),
    }
    facts = ReviewContext(people=facts.people, items=facts.items + (long_item,), relationships=facts.relationships)
    hits = _item_hits(run_tool("attested", PersonIdArgs(id="p-walter"), facts))
    letter = next(hit for hit in hits if hit.id == "doc-1916-letter")
    assert letter.quotes == ("I must tell you that Walter Whitlock was killed in the bombardment on the fifteenth.",)
    assert not any("rested at the camp" in q for q in letter.quotes)  # never the opening


def test_a_partial_answer_is_fed_back_verbatim_on_the_correction() -> None:
    """The transcript-going-back principle has a second surface —
    INSIDE an investigation, when the harness re-prompts after a partial
    response, the model's own words must go back too. The correction feeds
    the previous answer back verbatim."""
    partial = (
        '{"verdict": "uncertain", "reasoning": "The reviewer has no knowledge of Pearl and '
        'cannot confirm or deny the relationship."}'
    )
    verdict = (
        '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
        '"confidence": "dont_know", "note": "no knowledge", "findings": [], '
        '"question": "I\'ll leave her as she stands unless you\'d like to record what you remember as an estimate."}'
    )
    client = FakeClient([partial, verdict])
    result = investigate(
        client,
        text="I've no idea whether Pearl was Quentin's sister — I never met her.",
        person=_person(),
        who="Alex",
        facts=make_facts(),
    )
    # the second call carries the first response verbatim — the model's own
    # reasoning is its context, exactly as across turns
    assert partial in client.calls[1][1]
    assert result.relevant == "true"
    assert result.confidence == "dont_know"
    # and the trace logs the partial answer too — nothing the model said is lost
    assert any("verdict" in step.model for step in result.trace)


def test_the_attested_tool_matches_mentions_case_insensitively() -> None:
    """The attested tool matches the person's name case-insensitively, like
    its own quote extractor — an item whose only mention is lowercased (OCR
    text) must not be silently dropped, or the model concludes no document
    attests the person."""
    facts = make_facts()
    lower_item = {
        "id": "doc-ocr-letter",
        "title": "An OCR'd letter",
        "story": "the notes my aunt left say pearl was the one who kept the photographs.",
    }
    facts = ReviewContext(people=facts.people, items=facts.items + (lower_item,), relationships=facts.relationships)
    hits = _item_hits(run_tool("attested", PersonIdArgs(id="p-pearl"), facts))
    assert any(hit.id == "doc-ocr-letter" for hit in hits)
    quotes = next(hit for hit in hits if hit.id == "doc-ocr-letter").quotes
    assert quotes == ("the notes my aunt left say pearl was the one who kept the photographs.",)


def test_known_facts_mark_guess_statuses_never_attested() -> None:
    """The people table handed to the review holds the proposed person under
    review, and their import relation is listed as an attested fact with no
    status — the contradiction check could treat the unverified import guess
    as attested. Non-confirmed statuses are marked in the rendered facts."""
    proposed = Person.from_dict(
        {"id": "p-nova", "name": "Nova Whitlock", "relation": "cousin of Pearl", "status": "proposed"}
    )
    facts = make_facts()
    facts = ReviewContext(
        people=facts.people + (proposed,),
        items=facts.items,
        relationships=facts.relationships,
    )
    client = FakeClient(
        [
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "Grandma used to say so.", "question": "", "findings": []}'
        ]
    )
    _ = investigate(client, text="Grandma used to say so.", person=_person(), who="Alex", facts=facts)
    prompt = client.calls[0][1]
    assert "Nova Whitlock" in prompt
    assert "(status: proposed)" in prompt  # the guess is marked, never attested


def test_over_budget_tool_calls_are_logged_and_fed_back() -> None:
    """A tool-shaped response beyond the four-call budget is traced and fed
    back verbatim, never consumed and discarded — the completeness
    property: everything the model produced is fed back and logged."""
    tool = '{"tool": "search_people", "args": {"query": "Walter"}}'
    over = '{"tool": "search_people", "args": {"query": "Nora"}}'
    verdict = (
        '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
        '"confidence": "think_so", "note": "fine", "findings": []}'
    )
    client = FakeClient([tool, tool, tool, tool, over, verdict])
    result = investigate(
        client,
        text="Not sure about the brother link.",
        person=_person(),
        who="Alex",
        facts=make_facts(),
    )
    assert len(client.calls) == 6  # four digs, the over-budget turn, the verdict
    # the over-budget turn's own words are in the trace AND fed forward
    assert any(over in step.model for step in result.trace)
    assert over in client.calls[5][1]


def _search_facts() -> ReviewContext:
    """The items a search test reads: war, visit, title-only and apostrophe."""
    return ReviewContext(
        people=(),
        items=(
            {
                "id": "item-war",
                "title": "The war record",
                "story": "Walter Whitlock died on 15 September 1916, aged 21.",
            },
            {
                "id": "item-visit",
                "title": "A visit",
                "story": "We visited Walter in Mallowfield once, when the children were young.",
            },
            {
                "id": "item-boats",
                "title": "The boats at Mallowfield",
                "story": "Dad built the boats at Iron Wharf.",
            },
            {
                "id": "item-apostrophe",
                "title": "The letter",
                "story": "The letter from O'Brien arrived in May.",
            },
        ),
        relationships=(),
    )


def test_search_items_matches_every_word_in_any_order() -> None:
    hits = _item_hits(run_tool("search_items", SearchQueryArgs(query="walter 1916"), _search_facts()))
    assert [hit.id for hit in hits] == ["item-war"]


def test_search_items_matches_words_that_are_not_adjacent() -> None:
    hits = _item_hits(run_tool("search_items", SearchQueryArgs(query="walter mallowfield"), _search_facts()))
    assert [hit.id for hit in hits] == ["item-visit"]


def test_search_items_ignores_quotes_and_operators() -> None:
    facts = _search_facts()
    for query in ('"walter whitlock" died', "walter AND died", "walter or mallowfield"):
        assert _item_hits(run_tool("search_items", SearchQueryArgs(query=query), facts)), query


def test_search_items_searches_the_title() -> None:
    hits = _item_hits(run_tool("search_items", SearchQueryArgs(query="mallowfield"), _search_facts()))
    assert {hit.id for hit in hits} == {"item-visit", "item-boats"}


def test_search_items_handles_an_apostrophe() -> None:
    hits = _item_hits(run_tool("search_items", SearchQueryArgs(query="o'brien"), _search_facts()))
    assert [hit.id for hit in hits] == ["item-apostrophe"]


def test_search_items_names_the_words_a_miss_searched() -> None:
    result = run_tool("search_items", SearchQueryArgs(query="walter nowhere"), _search_facts())
    assert isinstance(result, ToolNote)
    assert "walter, nowhere" in result.note
    assert "try fewer words" in result.note


def test_search_items_rejects_a_query_with_no_words() -> None:
    result = run_tool("search_items", SearchQueryArgs(query="and or not near"), _search_facts())
    assert isinstance(result, ToolError)
    assert "no searchable words" in result.error


def test_item_search_ranks_the_richer_document_first() -> None:
    """A short title that only names the words must not outrank a long document
    that discusses them: mentions come first, then length (the context)."""
    index = ItemSearch.of(
        (
            {"id": "short", "title": "note", "story": "Walter died."},
            {
                "id": "long",
                "title": "note",
                "story": "The battalion rested all week and the mail arrived late. Walter died on the fifteenth.",
            },
            {"id": "mentions", "title": "note", "story": "Walter died. Walter died. Walter died."},
        )
    )
    assert index.search("walter died")[0] == "mentions"
    assert index.search("walter died")[1] == "long"


def test_item_search_requires_every_word() -> None:
    assert ItemSearch.of(_search_facts().items).search("walter 1917") == ()


def test_item_search_matches_accented_names() -> None:
    index = ItemSearch.of(({"id": "jose", "title": "José's letter", "story": "A note from José."},))
    assert index.search("josé") == ("jose",)
    assert index.search("JOSÉ") == ("jose",)
    assert index.search("jose") == ("jose",)
    plain = ItemSearch.of(({"id": "plain", "title": "Jose's letter", "story": "A note from Jose."},))
    assert plain.search("josé") == ("plain",)


def test_the_tool_harness_answers_every_dead_end_from_the_shared_texts() -> None:
    facts = _search_facts()

    def error(tool: str, args: Any) -> str:
        result = run_tool(tool, args, facts)
        assert isinstance(result, ToolError)
        return result.error

    def note(tool: str, args: Any) -> str:
        result = run_tool(tool, args, facts)
        assert isinstance(result, ToolNote)
        return result.note

    assert error("delete_person", None) == "unknown tool delete_person"
    assert error("search_people", SearchQueryArgs(query="")) == "query required"
    assert note("search_people", SearchQueryArgs(query="nowhere")) == "no matches"
    assert error("person", PersonIdArgs(id="p-ghost")) == "no person p-ghost"
    assert note("relationships", PersonIdArgs(id="p-ghost")) == "no recorded relationships"
    assert note("attested", PersonIdArgs(id="p-ghost")) == "no recorded items mention this person"
    assert error("search_items", SearchQueryArgs(query="")) == "query required"

    summary = run_tool("person", PersonIdArgs(id="p-walter"), make_facts())
    assert isinstance(summary, PersonSummary)
    assert "Walter Whitlock" in summary.name
    people = run_tool("search_people", SearchQueryArgs(query="walter"), make_facts())
    assert isinstance(people, list) and people and isinstance(people[0], PersonHit)
    edges = run_tool("relationships", PersonIdArgs(id="p-walter"), make_facts())
    assert isinstance(edges, list)
    first_edge = edges[0]
    assert isinstance(first_edge, dict)
    assert first_edge.get("kind") == "sibling"


def test_known_facts_render_dates_relations_and_draft_markers() -> None:
    facts = ReviewContext(
        people=(
            Person.from_dict(
                {
                    "id": "p-walter",
                    "name": "Walter Whitlock",
                    "relation": "brother of Pearl",
                    "status": "proposed",
                    "dob": {"date": "1895-01-02", "precision": "exact"},
                    "dod": {"date": "1916-09-15", "precision": "exact"},
                }
            ),
        ),
        items=(
            {
                "id": "item-draft",
                "title": "A draft letter",
                "story": "A machine-read sentence still being checked.",
                "transcription_status": "draft",
            },
            {"id": "item-transcript", "title": "A transcript", "transcription": "The spoken words."},
        ),
        relationships=(),
    )
    client = FakeClient(
        [
            '{"relevant": true, "contradiction": {"found": false, "detail": ""}, '
            '"confidence": "think_so", "note": "fine", "findings": []}'
        ]
    )
    investigate(client, text="Grandma said so.", person=_person(), who="Alex", facts=facts)
    prompt = client.calls[0][1]
    assert "(status: proposed)" in prompt
    assert "(born 1895-01-02)" in prompt
    assert "(died 1916-09-15)" in prompt
    assert "(relation: brother of Pearl)" in prompt
    assert "A draft letter (DRAFT TRANSCRIPTION — machine-read, unverified): A machine-read sentence" in prompt
    assert "A transcript: The spoken words." in prompt


def test_facts_ledger_skips_non_tool_steps_and_truncates_long_results() -> None:
    long_result = "x" * 500
    ledger = facts_ledger(
        (
            TraceStep(model="a verdict", reasoning="no tool"),
            TraceStep(model="", reasoning="", tool="attested", args={"id": "p-x"}, result=long_result),
        )
    )
    assert ledger.startswith('- attested({"id": "p-x"}) -> "')
    assert ledger.endswith("…")
    assert "x" * 400 not in ledger  # truncated before the limit, then marked


def test_review_message_covers_contradiction_steer_and_fallback() -> None:
    person = Person(id="p-pearl", name="Pearl Whitlock")
    conflict = ReviewVerdict(
        relevant="false",
        contradiction=Contradiction(found="true", detail="the war record says Walter died"),
    )
    assert (
        review_message(conflict, person)
        == "That doesn't match the records — the war record says Walter died. Which is right?"
    )
    off_topic = ReviewVerdict(relevant="false", note="the garden")
    assert "That's about the garden" in review_message(off_topic, person)
    ok = ReviewVerdict(relevant="true", findings=(Finding(text="The war record says he died."),), question="Which one?")
    assert review_message(ok, person) == "The documents show: The war record says he died. Which one?"
    assert review_message(ReviewVerdict(relevant="true"), person) == "Thank you — that's noted."


def test_the_verdict_record_delegates_rendering_and_messages_to_the_shared_engine() -> None:
    verdict = ReviewVerdict(
        relevant="true",
        findings=(Finding(text="The war record says he died.", item_id="item-war-record"),),
        question="Which one?",
        raw='{"relevant": true}',
        trace=(TraceStep(model="a turn", reasoning="a thought"),),
    )
    assert verdict.rendered() == "The documents show: The war record says he died. Which one?"
    evidence = verdict.evidence(system="the system prompt")
    assert "system:\nthe system prompt" in evidence
    assert "The documents show: The war record says he died." in evidence
    message = verdict.to_message("the answer")
    assert message.role == "assistant"
    assert message.text == "the answer"
    assert json.loads(message.thinking or "[]") == [{"model": "a turn", "reasoning": "a thought"}]


def test_verdict_from_dict_normalizes_through_the_shared_engine() -> None:
    verdict = ReviewVerdict.from_dict(
        {
            "relevant": " TRUE ",
            "contradiction": {"found": " TRUE ", "detail": "Walter died"},
            "confidence": " THINK_SO ",
            "findings": [{"text": " a quote ", "item_id": ""}, "bare", {"text": ""}],
            "question": " Why? ",
            "unknown": 7,
        }
    )
    assert verdict.relevant == "true"
    assert verdict.contradiction.found == "true"
    assert verdict.contradiction.detail == "Walter died"
    assert verdict.confidence == "think_so"
    assert verdict.findings == (Finding(text="a quote"), Finding(text="bare"))
    assert verdict.question == "Why?"
    assert verdict.extra == {"unknown": 7}
