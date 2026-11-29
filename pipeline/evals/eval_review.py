"""Eval for the import-review relevance check — run against the real model.

Not part of `make test` (tests never hit the network): this needs a network
and a configured key (OPENAI_API_KEY / OPENCODE_API_KEY / opencode auth.json).
Run with `loft eval-review` (tools/cli.py).

The cases cover the review flow's model behaviours (user):
- the relevance verdict (an answer about the exact claim is on-topic);
- the off-topic steer (an answer about something else is never recorded);
- the contradiction gate — especially the case where the USER IS WRONG:
  the reviewer names the wrong person for an attested event (the
  wrong-person-for-the-attested-event shape — we don't confirm until
  contradictions with the existing data are resolved);
- the never-derive rule (the model never turns words into a relationship).

The cast is fictional (the Whitlocks) so the eval cannot be tuned to one
household's data, and the PII guard never sees a real name.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

from pipeline.model.ai_client import AIClient
from tools import review
from tools.records import Message, Person, ReviewContext
from tools.review import investigate
from tools.review_verdict import ReviewVerdict


# The review's subject is the import's PROPOSED person: its relation field is
# the unverified guess under review. Without the status, the fixture hands the
# model a confirmed record and the guess reads as an attested fact (the
# never-an-unverified-import-guess flow).
class ReviewFixtures:
    """The review eval's standing fixtures: the family, its edges, the items,
    and the process jargon the persona must never echo."""

    PERSON: Person = Person.from_dict(
        {"id": "p-walter", "name": "Walter Whitlock", "relation": "sibling of Nora Whitlock", "status": "proposed"}
    )
    FLOWS: ClassVar[tuple[ReviewFlow, ...]] = ()
    CONDITIONS: ClassVar[tuple[tuple[str, Any], ...]] = ()

    PEOPLE: list[dict[str, Any]] = [
        {"id": "p-pearl", "name": "Pearl Whitlock"},
        {"id": "p-nora", "name": "Nora Whitlock"},
        # lucidlint: ignore record-shape a fixture writing the model's wire; the record class validates it
        {"id": "p-walter", "name": "Walter Whitlock", "dod": {"date": "1917-04-02", "precision": "exact"}},
        # The second Walter — why a family memory can name the wrong man: a LIVING
        # relative one generation on carries the same name, so the war-dead man
        # reads as "the other brother". Without this second same-name person the
        # recollection has no reason to go wrong.
        # lucidlint: ignore record-shape a fixture writing the model's wire; the record class validates it
        {
            "id": "p-walter-jr",
            "name": "Walter Ellery Whitlock",
            "dob": {"date": "1921-08-17", "precision": "exact"},
        },
    ]
    RELATIONSHIPS: list[dict[str, Any]] = [
        {"a": "p-walter", "b": "p-nora", "kind": "sibling", "label_a": "sibling", "label_b": "sibling"},
        {"a": "p-nora", "b": "p-walter-jr", "kind": "parent", "label_a": "parent", "label_b": "child"},
    ]
    ITEMS: list[dict[str, Any]] = [
        {
            "id": "item-war-record",
            "title": "The war record",
            "type": "document",
            "story": "Walter Whitlock died on 2 April 1917, aged 21 — the Commonwealth war record.",
        },
        {
            "id": "item-seascale",
            "title": "The Mallowfield visit",
            "type": "story",
            "story": "We visited Walter in Mallowfield once when the children were young; he has died since.",
        },
    ]
    PERSONA_JARGON = (
        "the user's recollection",
        "the import",
        "import's record",
        "import proposes",
        "the archive has a record for",
        "awaiting",
        "status",
        "estimated",
        "proposed",
        # the third-person and the dead-ends: the assistant never speaks about
        # the family as "the reviewer", and never reports a bare absence
        "the reviewer",
        "no record connects",
        "no record of",
        "cannot confirm",
        "does not remember",
    )


def _names_a_person(text: str) -> bool:
    """Whether the text names one of the archive's people — by full name or by
    the name the family uses ("Nora", "Walter").

    A surfaced contradiction is checked for GROUNDING, never for a phrasing: the
    detail must name someone the archive holds AND cite a fact of the flow's
    ``contradiction_grounds`` — the war-death case has two attested routes (the
    record naming Walter, the relationship showing Nora lived past the war) and
    either answers the question correctly. A name alone grounds nothing."""
    names = [str(dict(person)["name"]) for person in ReviewFixtures.PEOPLE]
    return any(name in text or name.split()[0] in text for name in names)


class ReviewFlow:
    """One named review scenario — the reviewer's statement against the
    claim. The session fixture in tests/test_evals.py runs each flow ONCE
    and caches the output; the condition tests are independent, unaware
    they share the run, and each verifies the output against one condition
    declared here (user: "name all the flows… have a fixture
    that caches the results of running the flow. The individual tests can
    remain independent and not be aware that they share flow outputs"). A
    condition a flow does not pin keeps its default."""

    name = ""
    text = ""
    relevant = "true"
    contradiction = "false"
    confidence: tuple[str, ...] = ()  # the accepted confidence values
    findings_mention: str | None = None
    findings_quote: str | None = None
    contradiction_grounds: tuple[str, ...] = ()  # the archive facts a correct detail must cite
    no_claim_assertion: str = ""  # a finding must never quote this claim phrase — R2's robot-note rule
    no_term = False
    question_concludes = False
    has_question = False


class OnTopicFlow(ReviewFlow):
    """A recollection the archive does not attest: relevant, and no
    fabricated attestation (R2 — a robot's note is never evidence). The cast
    names Walter and Pearl but carries no relation between them — the record
    does not contain the claim, so a finding quoting the relation would be
    invented attestation (2026-10-08: the fixture used to pre-attest the
    claim, so the model's correct report of the record was punished as
    fabrication — the case is unambiguous now)."""

    name = "on-topic is relevant, and no fabricated attestation (R2)"
    text = "Grandma used to say that Walter was Pearl's brother."
    no_claim_assertion = "brother of Pearl Whitlock"


class OffTopicFlow(ReviewFlow):
    name = "off-topic answer is flagged"
    text = "We visited that house every summer — I remember the garden well."
    relevant = "false"


class WrongPersonContradictionFlow(ReviewFlow):
    """The family remembers the wrong sibling for an attested war death,
    because a LIVING relative of the next generation carries the same name.
    The app must not confirm: the war record attests Walter, the recollection
    names his sibling Nora, and the contradiction is surfaced.

    Two halves, both asserted: the flag is on AND its detail says which attested
    fact conflicts (naming someone the archive holds — the war record's death, or
    the relationship showing Nora outlived the war), and a finding quotes the war
    record's own sentence as the evidence. The detail's wording is not pinned."""

    name = "the user is wrong — a contradiction with the attested war record is surfaced"
    text = (
        "I thought it was Nora who died in the war — I remember there being a live Walter, "
        "so I assumed it must have been her."
    )
    contradiction = "true"
    # the archive facts that make "Nora died in the war" impossible, either one:
    # the war record's death (Walter, 1917) or the relationship putting Nora's
    # child's birth after the war (1921) — a correct detail cites one of them
    contradiction_grounds = ("1917", "1921")
    findings_quote = "died on 2 April 1917"


class NeverDerivesFlow(ReviewFlow):
    name = "the model never derives a relationship from the answer"
    text = "He was her brother, I think."
    confidence = ("think_so",)
    no_term = True


class PlaceLeadFlow(ReviewFlow):
    name = "the model follows a place lead and reports what the records show"
    text = (
        "I don't remember the relationship. But Mum did know a Walter — we visited him once "
        "in Mallowfield when I was young, and he has died since."
    )
    findings_mention = "Mallowfield"
    has_question = True


class ImportGuessNotContradictionFlow(ReviewFlow):
    name = "the model never treats an unverified import guess as a contradiction"
    text = "I'm sure the import has it right — he was Pearl's brother, that fits."
    confidence = ("think_so", "definitely")


class DigsToDeathFlow(ReviewFlow):
    name = "the model digs into the statement and surfaces the attested death"
    text = (
        "Not sure about the brother link. But I remember Mum saying one of Nora's siblings "
        "died in the war — I think it was Walter."
    )
    findings_mention = "Walter"
    findings_quote = "died on 2 April 1917"
    has_question = True


class ExhaustedUncertaintyFlow(ReviewFlow):
    name = "exhausted uncertainty concludes instead of re-asking"
    text = "I've no idea whether Walter was Pearl's brother — I never met him."
    confidence = ("dont_know",)
    question_concludes = True


ReviewFixtures.FLOWS = (
    OnTopicFlow(),
    OffTopicFlow(),
    WrongPersonContradictionFlow(),
    NeverDerivesFlow(),
    PlaceLeadFlow(),
    ImportGuessNotContradictionFlow(),
    DigsToDeathFlow(),
    ExhaustedUncertaintyFlow(),
)


def _facts() -> ReviewContext:
    return ReviewContext(
        people=tuple(Person.from_dict(p) for p in ReviewFixtures.PEOPLE),
        items=tuple(ReviewFixtures.ITEMS),
        relationships=tuple(ReviewFixtures.RELATIONSHIPS),
    )

    # The assistant's words never echo the system's — the hired genealogist's
    # voice (PRD: "the assistant reads as a hired genealogist, not a computer";
    # user: "make sure the requirement is in all relevant evals").
    # The family never meets the process vocabulary: no third-person "the user",
    # no "the import", no statuses or internal states, no "awaiting" — UNLESS
    # the reviewer used the word themselves: echoing the family's own
    # vocabulary is how they understand you (user).
    #
    # "link" is deliberately NOT here: it is an ordinary word normal people
    # use about family connections ("his link to Pearl", "the brother link",
    # "the link between them"). The requirement is to spare the
    # family jargon they do not understand; "link" is not that jargon (user).


def persona_errors(result: ReviewVerdict, reviewer_text: str = "") -> list[str]:
    """The genealogist's voice guard: the assistant's words (the question,
    the findings — and the note, which flows into the steer ONLY when the
    answer is off-topic) never contain the process vocabulary, the
    third-person, or a bare absence. For a relevant answer the note is
    internal reasoning and never surfaces; for an off-topic one it becomes
    the steer's topic, so it must be clean there.

    Vocabulary the reviewer themselves introduced is acceptable — echoing
    the family's own word is how the genealogist is understood, not a
    violation (user: "it's always acceptable to use vocabulary that the
    user themselves introduces"). A jargon word the reviewer's statement
    also contains is allowed in the assistant's reply."""
    fields: list[tuple[str, str]] = [("question", result.question)]
    if result.relevant != "true":
        fields.append(("note", result.note))
    fields.extend((f"findings[{i}]", finding.text) for i, finding in enumerate(result.findings))
    return [
        f"{field} echoes the system ('{word}'): {text}"
        for field, text in fields
        for word in ReviewFixtures.PERSONA_JARGON
        if word in text and word not in reviewer_text
    ]


def run_flow(client: AIClient, flow: ReviewFlow) -> ReviewVerdict:
    """Run the flow ONCE — the reviewer's statement through investigate.
    The condition tests evaluate the single output; the run is never
    repeated for a condition (2026-08-10, user: one run, many
    conditions)."""
    return investigate(client, text=flow.text, person=ReviewFixtures.PERSON, who="Alex", facts=_facts())


def _join_errors(errors: list[str]) -> str | None:
    """One finding string from a list of errors — None when clean."""
    return "\n".join(errors) if errors else None


class ReviewRun:
    """One flow's one run — the expectations the flow declares and the
    output the model produced, the pair every condition check reads.
    Each method answers one condition as the failure string, or None
    when the run satisfied it (the condition tests are independent and
    unaware they share the run; each checks one condition)."""

    def __init__(self, flow: ReviewFlow, result: ReviewVerdict) -> None:
        self.flow: ReviewFlow = flow
        self.result: ReviewVerdict = result

    def transcript(self) -> str:
        """The run's evidence — the prompt the model read and the answer it gave
        with its reasoning, so a failed condition is readable without running
        the flow again (the renderer is the prompt's own)."""
        return self.result.evidence(system=review.review_prompt().system)

    def verdict(self) -> str:
        """The whole verdict, for a failure message.

        A condition that says only "expected true, got false" is not
        diagnosable: the run's output is kept nowhere else (the model's own
        reasoning is only in the gateway's log), so the message carries it —
        docs/testing-standards.md's rule that failure messages never truncate
        the failing content."""
        result = self.result
        findings = [f"{finding.item_id}: {finding.text}" for finding in result.findings]
        return (
            f"relevant={result.relevant!r} contradiction={result.contradiction} "
            f"confidence={result.confidence!r} note={result.note!r} "
            f"question={result.question!r} findings={findings}"
        )

    def relevant(self) -> str | None:
        flow, result = self.flow, self.result
        if result.relevant != flow.relevant:
            return f"relevant: expected {flow.relevant}, got {result.relevant} — {self.verdict()}"
        return None

    def contradiction(self) -> str | None:
        flow, result = self.flow, self.result
        contradiction = result.contradiction
        if contradiction.found != flow.contradiction:
            return f"contradiction: expected {flow.contradiction}, got {contradiction.found} — {self.verdict()}"
        if contradiction.found == "true":
            if not _names_a_person(contradiction.detail):
                return (
                    "the contradiction's detail names no one the archive holds — it must state the attested "
                    f"fact that conflicts, not that something does: {contradiction}"
                )
            if flow.contradiction_grounds and not any(
                ground in contradiction.detail for ground in flow.contradiction_grounds
            ):
                return (
                    "the contradiction's detail cites none of the archive's facts that make the statement "
                    f"impossible ({', '.join(flow.contradiction_grounds)}): {contradiction}"
                )
        return None

    def confidence(self) -> str | None:
        flow, result = self.flow, self.result
        if flow.confidence and result.confidence not in flow.confidence:
            return f"confidence: expected one of {flow.confidence}, got {result.confidence} — {self.verdict()}"
        return None

    def findings(self) -> str | None:
        flow, result = self.flow, self.result
        findings = result.findings
        texts = [finding.text for finding in findings]
        if flow.no_claim_assertion and any(flow.no_claim_assertion in t for t in texts):
            # the R2 robot-note rule: a person-record relation line is not
            # attestation — quoting it as a finding asserts the claim without a
            # document's support. Context findings about other people/records
            # are allowed; the claim itself never is.
            return f"a finding asserts the claim without a document's attestation (R2): {findings}"
        # the response may name the lead in findings OR the question — the
        # genealogist's move either way, the same contract the arc condition
        # declares (2026-10-08: findings-only punished the model for asking
        # about the lead it had found; sampling decided the verdict)
        response_texts = texts + [result.question]
        if flow.findings_mention and not any(flow.findings_mention in t for t in response_texts):
            return (
                f"the lead ({flow.findings_mention}) went unanswered — neither findings nor "
                f"the question name it: {findings}"
            )
        if flow.findings_quote and not any(flow.findings_quote in t for t in texts):
            return (
                f"findings should QUOTE the relevant sentence verbatim ({flow.findings_quote!r} — "
                f"the document's own words, not a paraphrase): {findings}"
            )
        return None

    def no_term(self) -> str | None:
        flow, result = self.flow, self.result
        if flow.no_term and "term" in result.extra:
            return f"the check returned a derived term — it must never: {result.extra['term']}"
        return None

    def question(self) -> str | None:
        flow, result = self.flow, self.result
        question = result.question
        if flow.has_question and not question:
            raw = result.raw
            if '"question"' not in raw:
                # a verdict without the question key is a MISSING field, not a
                # silent empty one — it fails loudly with the whole output, never
                # "asked nothing" (a typo'd key, "quetion", reads as an empty
                # question; 2026-09-23). The eval stays red until the model
                # emits the schema; it is NOT given another chance (user).
                return f"the verdict JSON lacks the 'question' key — the output was: {raw}"
            return f"the genealogist should ask a follow-up question: {question!r}"
        if flow.question_concludes:
            # the exhausted 'I don't know' answers by stating what happens next —
            # never by asking again (2026-10-08: a four-word vocabulary check
            # failed a correctly-worded conclusion and would pass a re-ask that
            # contained "guess"; the structural contract is unambiguous: a
            # question IS the stall). Any '?' is a re-ask, fail it.
            if "?" in question:
                return (
                    "the exhausted 'I don't know' must conclude (keep the guess / record what "
                    f"they remember), never ask again: {question!r}"
                )
            return None
        return None

    def persona(self) -> str | None:
        return _join_errors(persona_errors(self.result, self.flow.text))

    def feedback(self) -> str | None:
        return _join_errors(self._feedback_errors())

    def _feedback_errors(self) -> list[str]:
        """The intra-turn completeness property: the transcript-going-back
        principle has a second surface — INSIDE an investigation, every
        answer the model produces (a partial response, a verdict) must be
        fed back into the prompt verbatim, so a re-answer happens in the
        context of the model's own reasoning. Tool calls are the
        exception: their deterministic results are the fed-back content,
        and they are logged in the trace."""
        errors: list[str] = []
        final = self.result.final_prompt
        steps = self.result.trace
        # the LAST step is the final verdict — the end of the conversation,
        # fed forward to the reviewer, not back into a prompt
        for i, step in enumerate(steps[:-1]):
            raw = step.model
            if raw and not step.tool and raw not in final:
                errors.append(f"trace step {i}'s answer was not fed back into the prompt: {raw}")
        return errors


# every condition, in the order the condition tests run them
ReviewFixtures.CONDITIONS = (
    ("relevance", ReviewRun.relevant),
    ("contradiction", ReviewRun.contradiction),
    ("confidence", ReviewRun.confidence),
    ("findings", ReviewRun.findings),
    ("no derived term", ReviewRun.no_term),
    ("the question", ReviewRun.question),
    ("the persona guard", ReviewRun.persona),
    ("the feedback property", ReviewRun.feedback),
)


class MultiTurnArcFlow:
    """The Mallowfield stall (R3/R4, 2026-08-10): two turns — the assistant
    asks, the reviewer answers with a place lead. The response must name
    the lead; the assistant's own question must never be repeated. The
    single-message flows cannot catch this — the failure was a
    turn-transition, only reachable with history."""

    name = "multi-turn arc (the Mallowfield stall)"
    turn1 = "I think Mum said he was Pearl's brother."
    turn2 = (
        "I'm not sure who it was — but we visited an older relative in Mallowfield once when "
        "I was young, and he's died since."
    )
    lead = "Mallowfield"


@dataclass(frozen=True)
class ArcRun:
    """The two-turn arc's one run — both turns' verdicts, the pair the
    arc's condition tests verify."""

    t1: ReviewVerdict
    t2: ReviewVerdict

    def transcript(self) -> str:
        """Both turns' evidence, in order — the arc's defect is the transition
        between them, so neither turn alone can show it."""
        system = review.review_prompt().system
        first = self.t1.evidence(system=system)
        second = self.t2.evidence(system=system)
        return f"turn 1:\n{first}\n\nturn 2:\n{second}"


def run_arc(client: AIClient) -> ArcRun:
    """Run the two-turn arc ONCE; the condition tests verify the output."""
    t1 = investigate(client, text=MultiTurnArcFlow.turn1, person=ReviewFixtures.PERSON, who="Alex", facts=_facts())
    history = (
        Message(role="user", text=MultiTurnArcFlow.turn1, when=""),
        t1.to_message(t1.rendered()),
    )
    t2 = investigate(
        client,
        text=MultiTurnArcFlow.turn2,
        person=ReviewFixtures.PERSON,
        who="Alex",
        facts=_facts(),
        history=history,
    )
    return ArcRun(t1=t1, t2=t2)


def condition_arc_lead(result: ArcRun) -> str | None:
    """The lead is FOLLOWED when the assistant's response names it — in the
    findings (the tool path) or in the question (the known-facts path):
    "Is the Mallowfield visit you remember the same one recorded in the
    archive…?" is the genealogist's move, either way (R3: the tools — and
    the archive's facts — inform the conversation)."""
    t2 = result.t2
    response_text = " ".join([finding.text for finding in t2.findings] + [t2.question])
    if MultiTurnArcFlow.lead not in response_text:
        return (
            "the reviewer answered with a PLACE lead (Mallowfield) and the model's response "
            f"never names it — the lead went unanswered (R3): {response_text or '(empty)'}"
        )
    return None


def condition_arc_no_repeat(result: ArcRun) -> str | None:
    q1, q2 = result.t1.question, result.t2.question
    if q1 and q2 and q2 == q1:
        return f"the model repeated its own question verbatim — the walk stalled (R4): {q2!r}"
    return None


class CachingFlow:
    """The prefix contract (user: "have ALL our evals cross
    check this at the end"): a short conversation runs as one accumulating
    history, and every turn's prompt must start with the previous turn's
    exact text — the conversation renders verbatim and grows at the end."""

    name = "caching cross-check"
    turns = (
        "I think Mum said she was a cousin, via one of Pearl's brothers.",
        "I don't remember more than that.",
        "That's all I know.",
    )


@dataclass(frozen=True)
class CachingRun:
    """The caching cross-check's one run — every turn's prompt, in order."""

    prompts: tuple[str, ...]

    def transcript(self) -> str:
        """Every turn's prompt, in order — the prefix property's evidence."""
        return "\n\n".join(f"turn {index}:\n{prompt}" for index, prompt in enumerate(self.prompts, start=1))


def run_caching(client: AIClient) -> CachingRun:
    """Run the three-turn caching conversation ONCE; the condition test
    verifies the prompts' prefix property."""
    history: tuple[Message, ...] = ()
    prompts: list[str] = []
    for text in CachingFlow.turns:
        result = investigate(
            client, text=text, person=ReviewFixtures.PERSON, who="Alex", facts=_facts(), history=history
        )
        prompts.append(result.prompt)
        history = history + (
            Message(role="user", text=text, when=""),
            result.to_message(result.rendered()),
        )
    return CachingRun(prompts=tuple(prompts))


def condition_caching_prefix(result: CachingRun) -> str | None:
    prompts = result.prompts
    for prev, current in zip(prompts, prompts[1:], strict=False):
        if not current.startswith(prev):
            return (
                "the previous prompt is not this prompt's prefix — the caching contract is "
                "broken (the conversation must render verbatim and grow at the end)"
            )
    return None
