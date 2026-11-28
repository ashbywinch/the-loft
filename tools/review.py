"""The import review (user): the review resolves the
DISPOSITION of each proposed link in the chat — attested, estimated (with
the reviewer's own words recorded verbatim as the basis), pending, or
deleted. The model never invents relationships: ``check_relevance`` only
decides whether a free-text answer addresses the exact claim under review
(the walk's "your ex-husband" failure came from the old relation
inference — a random ancestor resolved to the narrator's own spouse). The
decision vocabulary is NOT the status vocabulary: "confirm" is a status,
never an action.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Protocol

from loft.live.text_index import TextIndex
from pipeline.model.ai_client import AIClientError, json_object
from tools.decision_basis import DecisionBasis
from tools.item_hit import ItemHit
from tools.memory import ElicitationError
from tools.person_hit import PersonHit
from tools.person_id_args import PersonIdArgs
from tools.person_summary import PersonSummary
from tools.records import Message, Person, ReviewContext
from tools.review_verdict import ReviewVerdict
from tools.search_query_args import SearchQueryArgs
from tools.tool_error import ToolError
from tools.tool_note import ToolNote
from tools.trace_step import TraceStep

logger = logging.getLogger(__name__)


def _relevant_sentences(text: str, needles: tuple[str, ...], limit: int = 3) -> list[str]:
    """The sentences of a document that mention any needle — the RELEVANT
    part to quote, never the opening (user: the tools returned the
    document's first 200-300 characters, so the model could only quote
    the opening). Returns up to ``limit`` matching sentences, capped in
    length, or the first content sentence when nothing matches (a
    fallback, never silence)."""
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    # case-insensitive: search_items lowercases its query, so "Seascale"
    # must still match "seascale" — a case-sensitive match returns the
    # document's opening sentences instead of the relevant ones
    lower = [s.lower() for s in sentences]
    hits = [s for s, lowered in zip(sentences, lower, strict=True) if any(n.lower() in lowered for n in needles)]
    pool = hits or sentences
    return [s[:300] for s in pool[:limit]]


class DeliberatingClient(Protocol):
    """The model seam the investigation needs: the chat call, plus the
    deliberation the last reply carried.

    ``last_reasoning`` is part of *this* contract because the review judges on
    it — a turn that carried none answered from the surface, and the review has
    to be able to tell. Callers that do not care about deliberation (memory's
    elicitation, the identifier's read) keep the narrower seam.
    """

    @property
    def last_reasoning(self) -> str: ...

    def chat(self, system: str, user: str, *, reasoning: bool = False) -> str: ...


def _known_facts(facts: ReviewContext) -> str:
    """The archive's attested facts for the contradiction check — the
    people (deaths + relations) and the recorded items' stories, read
    through the typed context (the Knowledge's converted models drop the
    dod and the stories, so the investigation reads the raw projection)."""
    lines = ["People:"]
    for p in facts.people:
        bits = [f"  {p.id} — {p.name}"]
        # proposed/estimated are guesses, never attested facts — the people
        # table handed to the review still holds the proposed person under
        # review, so their import relation must be marked, or the
        # contradiction check treats the guess as attested (the
        # never-an-unverified-import-guess rule)
        if p.status != "confirmed":
            bits.append(f"(status: {p.status})")
        if p.dob:
            bits.append(f"(born {p.dob.date})")
        if p.dod:
            bits.append(f"(died {p.dod.date})")
        if p.relation:
            bits.append(f"(relation: {p.relation})")
        lines.append(" ".join(bits))
    lines.append("Recorded items:")
    for it in facts.items:
        story = (it.get("story") or it.get("transcription") or "").strip()
        if story:
            # Rule L: a draft transcription is marked — the model must
            # know which texts are unverified so it never quotes one as
            # the document's own words
            draft = (
                " (DRAFT TRANSCRIPTION — machine-read, unverified)" if it.get("transcription_status") == "draft" else ""
            )
            lines.append(f"  {it.get('id')} — {it.get('title', '')}{draft}: {story[:200]}")
    return "\n".join(lines)


def _facts_ledger(trace: Sequence[TraceStep], limit: int = 400) -> str:
    """The deduplicated facts ledger — one line per (tool, args), last
    value wins — placed at the END of the prompt so the model consults
    what it already gathered instead of re-deriving or re-querying it.
    The analysis-paralysis stall circles on exactly that: the model
    re-reads tool results buried in the growing transcript and debates
    further queries (arXiv:2502.08235's Analysis Paralysis; the
    deduplicated-ledger fix from the tool-loop practice literature).
    Each line truncates to ``limit`` characters; the full result stays
    in the transcript above."""
    lines: dict[tuple[str, str], str] = {}
    for step in trace:
        if not step.tool:
            continue
        args = json.dumps(step.args or {}, sort_keys=True)
        # default=repr: an unserializable tool result serializes as its
        # repr instead of raising — the ledger must never crash the
        # investigation on an exotic payload (lucidlint: no swallow to
        # flag, the fallback is declarative)
        result = json.dumps(step.result, ensure_ascii=True, default=repr)
        if len(result) > limit:
            result = result[:limit] + "…"
        lines[(step.tool, args)] = f"- {step.tool}({args}) -> {result}"
    return "\n".join(lines.values())


# The tool-call arguments the model may send — two shapes: a query for the
# search tools, a person id for the lookups. The harness parses the model's
# wire into the shape and dispatches on the tool's name.
ToolArgs = SearchQueryArgs | PersonIdArgs

# The results the read-only tools answer with: the records the model reads,
# or the archive's own relationship edges verbatim (the people table already
# holds them as its wire records, so the harness passes them through).
ToolHit = PersonHit | PersonSummary | ItemHit
# One entry of a tool's LIST result: a hit record, or an archive edge's own
# wire record.
ToolEntry = ToolHit | dict[str, Any]
ToolResult = ToolError | ToolNote | ToolHit | list[ToolEntry]


class _ReviewTools:
    """The review's read-only tool harness — owns the ReviewContext (the
    facts) every tool reads, the (args, facts) data clump the tool functions
    used to thread. The model can look things up but never change them."""

    # the read-only tools the model may call — method names, dispatched by
    # lookup (a chain of five identical-shaped branches is duplication)
    _TOOLS = ("search_people", "person", "relationships", "attested", "search_items")

    def __init__(self, facts: ReviewContext) -> None:
        self._facts: ReviewContext = facts

    def run(self, tool: str, args: ToolArgs | None) -> ToolResult:
        """One tool call — the tool's own method with its own argument
        record, or the error result for a tool this harness does not have
        (the model's mistake, never a crash)."""
        if args is None or tool not in self._TOOLS:
            return ToolError(f"unknown tool {tool}")
        return getattr(self, tool)(args)

    def search_people(self, args: SearchQueryArgs) -> ToolResult:
        if not args.query:
            return ToolError("query required")
        hits: list[ToolEntry] = [
            PersonHit(id=p.id, name=p.name, relation=p.relation)
            for p in self._facts.people
            if args.query in p.name.lower() or args.query in (p.relation or "").lower()
        ]
        return hits[:10] or ToolNote("no matches")

    def person(self, args: PersonIdArgs) -> ToolResult:
        p = next((x for x in self._facts.people if x.id == args.id), None)
        return (
            PersonSummary(id=p.id, name=p.name, relation=p.relation, status=p.status)
            if p
            else ToolError(f"no person {args.id}")
        )

    def relationships(self, args: PersonIdArgs) -> ToolResult:
        edges: list[ToolEntry] = [
            edge for edge in self._facts.relationships if edge.get("a") == args.id or edge.get("b") == args.id
        ]
        return edges or ToolNote("no recorded relationships")

    def attested(self, args: PersonIdArgs) -> ToolResult:
        """The recorded items that mention the person — their attested facts.
        The sentences that MENTION the person are the part that attests the
        fact, quotable verbatim — with the person's name
        and first name as the needles. The item's structured involvement (its
        people ids) or the prose naming the person both count — real
        transcriptions mention names, never ids. Case-insensitive: OCR and
        captured text frequently differ in case, so an item whose only
        mention is lowercased must not be silently dropped at the door."""
        p = next((x for x in self._facts.people if x.id == args.id), None)
        needles = (p.name, p.name.split()[0]) if p else (args.id,)
        lowered = [n.lower() for n in needles]
        results: list[ToolEntry] = []
        for it in self._facts.items:
            text = it.get("story") or it.get("transcription") or ""
            involved = args.id in it.get("people", [])
            if involved or any(n in text.lower() for n in lowered):
                results.append(
                    ItemHit(
                        id=it["id"],
                        title=it["title"],
                        draft=it.get("transcription_status") == "draft",
                        quotes=tuple(_relevant_sentences(text, needles)),
                    )
                )
        return results or ToolNote("no recorded items mention this person")

    def search_items(self, args: SearchQueryArgs) -> ToolResult:
        """The recorded items that mention every word of the query — follow a
        place or an event the reviewer brings up (a visit, a town, a death).

        Words, not a phrase: "walter 1917" finds the war record, where a
        substring test finds nothing. Quotes and operators are punctuation."""
        terms = TextIndex.terms(args.query)
        if not terms:
            return ToolError("query required: one or more words")
        by_id = {str(it["id"]): it for it in self._facts.items if it.get("story") or it.get("transcription")}
        index = TextIndex(
            (doc_id, (it.get("story") or "") + "\n" + (it.get("transcription") or "")) for doc_id, it in by_id.items()
        )
        hits: list[ToolEntry] = [
            ItemHit(
                id=doc_id,
                title=by_id[doc_id]["title"],
                draft=by_id[doc_id].get("transcription_status") == "draft",
                quotes=tuple(
                    _relevant_sentences(
                        (by_id[doc_id].get("story") or "") + "\n" + (by_id[doc_id].get("transcription") or ""),
                        tuple(terms),
                    )
                ),
            )
            for doc_id, _rank in index.search(args.query, limit=5)
        ]
        return hits or ToolNote(f"no recorded item mentions all of: {', '.join(terms)} — try fewer words")


# lucidlint: ignore record-shape the tool result's wire
def _wire_result(result: ToolResult | ToolEntry) -> Any:
    """A tool result as the model's wire form — a record's own dict, a list
    of them, or the archive's relationship edges verbatim (the facts table
    already holds them as its wire records)."""
    if isinstance(result, list):
        return [_wire_result(item) for item in result]
    if isinstance(result, dict):
        return result
    return result.to_dict()


def _tool_args(tool: str, raw: Mapping[str, Any]) -> ToolArgs | None:
    """The model's tool-call arguments as the tool's own record — None for a
    tool this harness does not have (the model's mistake, answered with the
    error result)."""
    match tool:
        case "search_people":
            return SearchQueryArgs.from_dict(raw)
        case "person":
            return PersonIdArgs.from_dict(raw)
        case "relationships":
            return PersonIdArgs.from_dict(raw)
        case "attested":
            return PersonIdArgs.from_dict(raw)
        case "search_items":
            return SearchQueryArgs.from_dict(raw)
    return None


def run_tool(tool: str, args: ToolArgs | None, facts: ReviewContext) -> ToolResult:
    """The read-only tool harness — the model can look things up but never
    change them: the model digs up the existing situation, never edits it.
    ``args`` is the tool's own argument record — None for a tool the harness
    does not have, answered with the error result. Public and documented so
    the tests exercise the real harness, never a private symbol."""
    return _ReviewTools(facts).run(tool, args)


def assistant_message(verdict: ReviewVerdict, person: Person) -> str:
    """The assistant's rendered words for one investigation response — what
    the family sees, verbatim. The server builds the words;
    the app shows them unmodified; the record stores them. The model's
    internal note never surfaces."""
    parts: list[str] = []
    if verdict.findings:
        parts.append("The documents show: " + " ".join(finding.text for finding in verdict.findings))
    if verdict.question:
        parts.append(verdict.question)
    return " ".join(parts)


def confirmation_message(name: str, decision: str, basis: DecisionBasis | None) -> str:
    """The assistant's rendered confirmation — the receipt the family sees,
    in the genealogist's voice, naming the consequence (the vocabulary is
    the family's, never the statuses': fact / guess / left for later /
    delete — user)."""
    if decision == "attested":
        return f"Done — {name} joins the tree as a fact."
    if decision == "estimated":
        text = (basis.text if basis else "") or "a guess"
        return f"Done — I've recorded {name} as a guess: '{text}'."
    if decision == "delete":
        return f"Done — {name} is not recorded after all."
    return f"{name} stays out of the tree for now — we can pick it up later."


def steer_message(person: Person, note: str) -> str:
    """The off-topic steer — the genealogist's words, never the model's
    internal note."""
    return (
        f"That's about {note or 'something else'} — let's come back to {person.name}: does that fit what you remember?"
    )


def render_history(messages: tuple[Message, ...]) -> str:
    """The conversation so far, verbatim — the family's words and the
    assistant's reasoning and speech, in order — so the model sees the
    whole arc (user: the model needs its own history to do its job)."""
    lines: list[str] = []
    # branching append: user vs assistant, and the assistant also emits a conditional
    # reasoning line — a comprehension would need sentinel tuples
    for m in messages:
        if m.role == "user":
            lines.append(f"[family] {m.text}")
        else:
            if m.thinking:
                lines.append(f"[assistant reasoning] {m.thinking}")
            lines.append(f"[assistant] {m.text}")
    return "\n".join(lines)


def _deliberated(client: DeliberatingClient, prompt: str, user: str) -> str:
    """One turn that must carry its deliberation.

    The provider answers some draws with no reasoning at all, and a judgement
    made without it is thinner than the one asked for — the failing contradiction
    eval was such a draw, and it read a record as compatible with the statement.
    A draw that carried none is replaced ONCE: the same prompt, a fresh sample,
    because the question did not change. A second undeliberated draw is used and
    logged, because a provider that omits it every time is a provider change, and
    the eval is what detects that rather than a longer retry ladder here.
    """
    raw = client.chat(prompt, user, reasoning=True)
    deliberation = getattr(client, "last_reasoning", None)
    if deliberation is None:
        # the seam declares the property, so this client does not meet it: say so
        # rather than treating the turn as deliberate
        logger.warning("review: this client reports no deliberation — a surface answer cannot be told apart")
    elif deliberation == "":
        logger.warning("review: the model answered without its deliberation — drawing again")
        raw = client.chat(prompt, user, reasoning=True)
    return raw


# the reviewer identity, the facts context, the history — a parameter object would add ceremony at the DI boundary
# lucidlint: ignore long-param-list the investigation's inputs — the client seam, the answer, the person under review,
class Investigation:
    """The tool-using review's budget and its read-only tools' description."""

    MAX_STEPS = 6  # the digs plus room for a verdict correction
    VERDICT_AND_CORRECTION_TURNS = 3  # the loop's turns beyond the digs: the verdict, a correction, and slack
    MAX_TOOL_CALLS = 4  # the investigation's tool-call budget before the model must conclude

    TOOLS_DESC = """You can investigate the archive with these READ-ONLY tools:

- search_people({"query": "<name or relation text>"}): people whose name
  matches, with their ids.
- person({"id": "<person id>"}): one person's record — dates, relation,
  status.
- relationships({"id": "<person id>"}): the recorded family edges touching
  that person.
- attested({"id": "<person id>"}): the recorded items (letters, records,
  stories) that mention the person — their attested facts.
- search_items({"query": "<a place, a town, an event, a phrase>"}): the
  recorded items whose text mentions it — follow a place or an event the
  reviewer brings up (a visit, a town, a death).

To call a tool, return ONLY JSON: {"tool": "<name>", "args": {...}}.
The tool's result will be appended and you may call another. When you have
enough to answer, return the verdict JSON.

Deliberate in ONE short pass: at most four tool calls in one round, and
each of the four decisions (leads, search, relevance, contradiction)
made exactly once. After each tool call a "Facts already gathered"
ledger is appended — it is deduplicated and last-value-wins: consult it
and NEVER re-fetch a fact it already lists, and once it covers your
planned leads, stop deliberating about further calls and emit the
verdict. The ledger is only an INDEX of the tool results — it changes
nothing about what counts as a finding: relationship/person lines in it
are not evidence (the person-record rule), and a document the tools
surfaced is STILL a finding to report even when the ledger lists it.
Never re-analyse a decision
you have already made, never re-plan a search you have already planned,
and never restate the reviewer's statement back to yourself. If you
catch yourself repeating a step, stop and emit the verdict."""


def _claim(person: Person) -> str:
    """The app's question about the document under review, with the record's
    own relation language when it has one — the model echoes the claim's
    words, so the wording is family language, never the system's."""
    # The claim is the APP's question about the document the family uploaded:
    # the app has read it and is checking what it says. "The family is
    # checking" would read as the family asking, and a statement about the
    # document's own subject — a death in the war — would look like a
    # different question entirely.
    claim = f"whether {person.name} was related to the family"
    if person.relation:
        # family language, never the system's — the model echoes the claim's
        # own words, and the persona rule forbids 'the import'/'proposes'/
        # 'link' (the prompt must not model the jargon it forbids)
        claim += f" — the record under review says: {person.relation}"
    return claim


def _review_user(*, who: str, claim: str, facts: ReviewContext, conversation: str) -> str:
    """The investigator's user turn: who is reviewing, the claim, the attested
    facts, the four decisions, the tools, and the conversation last (the
    prompt-cache prefix is the previous prompt's exact text)."""
    return "\n\n".join(
        [
            f"Reviewer: {who or 'unknown'}",
            # the conversation's frame: the family uploaded a document, the app
            # read it, and it is the app that is checking
            "The family have uploaded a document to the archive; the app has read "
            "it and is asking them to confirm what it says against what they know.",
            f"The claim under review: {claim}.",
            "Known family (the archive's attested facts):\n" + _known_facts(facts),
            "Decide these four things, in this order, once each. Then answer.\n"
            "1. LEADS. What the statement names: a person, a place, an event, a "
            "death, a marriage, a kinship claim. A vague memory names nothing.\n"
            "2. SEARCH. Search every lead before judging anything: search_items "
            "for places and events, person/relationships/attested for people. A "
            "lead is answered in a finding — the document's own words — even when "
            "the answer is that it is not the one they mean.\n"
            "3. RELEVANCE. The claim is about people and what befell them, so a "
            "statement bears on it when it names a person — the claim's person, any "
            "family member — or an event, a death, a marriage, a kinship, or an "
            "uncertainty about any of them. A place is only ever where something "
            "happened: on its own it settles nothing about who anyone was, so a "
            "statement that names nothing but a place, or a thing ('that house', "
            "'the garden'), is about something else, however well a search matches "
            "it.\n"
            "4. CONTRADICTION. This flag is the reviewer's statement measured "
            "against the records — never the claim under review: a statement can "
            "leave the kinship itself untouched and still assert what the records "
            "forbid ('it was Nora who died in the war' says nothing about who is "
            "whose sibling, and is still a contradiction because the war record's "
            "death is Walter's). Ask whether the records could make the statement "
            "true of someone they hold — another person of that name, another "
            "sibling, a date their own evidence allows. A same-name person can "
            "explain who is meant; it never moves an attested event onto someone "
            "else. If the records could accommodate the statement, it is not a "
            "contradiction: ask which one they mean, report what the records say in "
            "a finding, and leave the flag off. Flag it when nothing in the records "
            "can accommodate it — the statement puts an attested event on someone "
            "who cannot be the person it happened to. A missing record is not a "
            "contradiction, and a detail worth keeping goes in a finding. A hedge "
            "about their own memory ('I thought it was Nora') does not soften the "
            "flag; it decides the confidence.",
            "Your question asks for what only the reviewer can supply: one thing, "
            "about what you still need. Once they have said they cannot recall, "
            "nothing they can supply remains — state what you will do with the "
            "claim, keep it as it stands or record what they remember, and end. A "
            "lead you noticed then is a finding, never a new question. The "
            "conclusion is a statement, not a question, and nothing follows it.",
            "When the reviewer has already spoken, treat their latest line as a new "
            "statement: follow its leads, and never repeat an earlier question in "
            "substance or in words.",
            Investigation.TOOLS_DESC,
            # the conversation — the growing part — sits LAST so the
            # previous prompt's exact text is this prompt's prefix (the
            # prompt-cache reuses it). The family's latest line is part of
            # the same render: a message that re-answers an earlier
            # question is seen in the whole arc.
            "The conversation (verbatim — the family's words and your own previous "
            "reasoning and replies; the family's latest line may be re-answering an "
            "EARLIER question of yours that misunderstood them, so consider the whole "
            f"arc):\n{conversation}",
        ]
    )


@dataclass(frozen=True)
class ReviewPrompt:
    """The investigator's static prompt and the verdict schema it must return."""

    system: str
    verdict: str


def _review_prompt() -> ReviewPrompt:
    """The static investigator prompt and the verdict schema — the schema is
    in the INITIAL prompt, because revealing it only on the correction branch
    made every first call fail once and doubled every exchange."""
    prompt = (
        "You are the family's genealogist — a friendly, professional researcher "
        "talking to the family about their own archive.\n\n"
        "Speak in plain family language: say what the records say ('the war record "
        'says…\'); never the process vocabulary: no "the import", no statuses '
        '(proposed/estimated/confirmed), no "link", no "the archive has a '
        'record for". If the reviewer uses such a word, you may echo it back.\n\n'
        "Investigate with the read-only tools, then return the verdict. Never "
        "derive a relationship, guess a kinship, or infer who the reviewer is "
        "related to — the reviewer's words are recorded verbatim or not at all. "
        "Write every word in English; quote a document in its own words.\n\n"
        "Do not reword a decided sentence, list alternative questions, or "
        "re-read your own draft."
    )
    verdict = (
        '{"relevant": true|false, '
        '"contradiction": {"found": true|false, "detail": "<the attested fact that '
        'conflicts, or empty>"}, '
        '"confidence": "<definitely|think_so|dont_know|think_not|definitely_not|unclear>", '
        '"note": "<one short sentence in the family\'s terms when relevant; when not, only '
        "the topic; never the reasoning or 'the reviewer'>\", "
        '"findings": [{"text": "<one sentence in the family\'s voice (\'your recollection\', '
        "'you said'), naming the specific document and its exact quoted sentence; never "
        "'the records'/'the archive'/'the import'; never an absence; a person "
        "record is not evidence; quote only verified, non-draft text; report a matching "
        "item the reviewer's place or event names and ask if it is the same>\", "
        '"item_id": "<the document id from the tool results>"}], '
        '"question": "<the genealogist\'s next question in the family\'s words, or a short '
        'conclusion when they have no knowledge and no lead; no process vocabulary>"}'
    )
    # the confidence field is the reviewer's certainty, not the model's — every
    # value the schema offers is named here, or the model has to invent a mapping
    verdict += (
        "\nConfidence is the reviewer's own certainty, read from their words:\n"
        "- they assert it -> definitely; they hedge it -> think_so;\n"
        "- they deny it -> definitely_not; they hedge the denial -> think_not;\n"
        "- they offer a guess they do not commit to -> unclear;\n"
        "- they have nothing to go on -> dont_know ('I don't know', 'no idea', "
        "'can't recall', 'I never knew'), and a reason for knowing nothing ('I "
        "never met him', 'it was before my time') leaves it dont_know: a reason "
        "is not a guess.\n"
        "Their words always decide."
    )
    # the verdict shape must be in the INITIAL prompt — the schema was only
    # revealed in the correction branch, so every first call was rejected
    # once before the shape appeared, doubling the cost of every exchange
    prompt = prompt + "\n\nReturn ONLY the verdict JSON, in exactly this shape:\n" + verdict
    prompt += (
        "\n\nThe verdict MUST contain ALL of these keys, spelled exactly as written — "
        "relevant, contradiction, confidence, note, findings, question — no others, "
        "no misspellings, no missing keys (a misspelled key is a failed verdict)."
    )
    return ReviewPrompt(prompt, verdict)


# the reviewer identity, the facts context, the history — a parameter object would add ceremony at the DI boundary
# lucidlint: ignore long-param-list the investigation's inputs — the client seam, the answer, the person under review,
def investigate(
    client: DeliberatingClient,
    *,
    text: str,
    person: Person,
    who: str,
    facts: ReviewContext,
    history: tuple[Message, ...] = (),
) -> ReviewVerdict:
    """The tool-using review of a free-text answer (user): the
    model can call the archive's read-only lookups to dig into the
    reviewer's statement — follow the leads and surface what the archive
    already attests — then return the ReviewVerdict: the check's answers,
    the findings the tools surfaced, and the genealogist's question. *history* is the
    conversation so far (the messages, including the model's own previous
    reasoning), rendered verbatim into the prompt — the model always sees
    its own history, so a message that re-answers an earlier question is
    recognised as such. The findings are the digging's results — shown to
    the reviewer. The tools are read-only: the decisions stay in the app's
    flow. The never-derive rule holds — the model reports what it finds,
    it never invents a kinship. ``raw`` is the model's final raw output,
    stored verbatim as the turn's thinking."""
    text = str(text or "").strip()
    if not text:
        raise ElicitationError("no answer given")
    claim = _claim(person)
    # the conversation renders uniformly and sits LAST in the prompt — the
    # static part comes first, so the previous prompt's exact text is the
    # current prompt's prefix (the model's prompt-cache reuses it)
    conversation = render_history(history + (Message(role="user", text=text, when=""),))
    user = _review_user(who=who, claim=claim, facts=facts, conversation=conversation)
    review_prompt = _review_prompt()
    tool_calls = 0
    trace: list[TraceStep] = []
    # the stable prompt — the static plus the conversation before the
    # loop's tool dynamics — is the caching prefix: the next call's stable
    # prompt starts with this one (the tool results are logged in the
    # trace, not in the prefix)
    base_prompt = user
    for _ in range(
        Investigation.MAX_STEPS + Investigation.VERDICT_AND_CORRECTION_TURNS
    ):  # the digs, plus the verdict and a correction
        try:
            raw = _deliberated(client, review_prompt.system, user)
            parsed = json_object(raw)
        except AIClientError as e:
            raise ElicitationError(f"investigation failed: {e}") from e
        parsed_dict = parsed if isinstance(parsed, dict) else {}
        tool = str(parsed_dict.get("tool", "") or "").strip()
        reasoning = getattr(client, "last_reasoning", "")
        if tool:
            tool_calls += 1
            if tool_calls > Investigation.MAX_TOOL_CALLS:
                # an over-budget tool-shaped turn is still the model's own
                # words — logged in the trace AND fed back verbatim, never
                # discarded (the completeness property — everything the model
                # produced is fed back and logged)
                trace.append(TraceStep(model=raw, reasoning=reasoning))
                user += (
                    "\n\n[your previous answer] "
                    + raw
                    + "\n\nNo more tool calls are allowed — conclude with the verdict JSON now."
                )
                continue
            raw_args = parsed_dict.get("args")
            wire_args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
            args = _tool_args(tool, wire_args)
            wire = _wire_result(run_tool(tool, args, facts))
            trace.append(TraceStep(model=raw, reasoning=reasoning, tool=tool, args=wire_args, result=wire))
            user += f"\n\nTool result ({tool}): {wire!r}"
            # the facts ledger sits LAST — the most salient position — and
            # is deduplicated/last-value-wins: the model consults what it
            # has instead of re-deriving it or debating further queries
            user += (
                "\n\nFacts already gathered (deduplicated, last value wins — "
                "consult this, never re-fetch a fact you have):\n" + _facts_ledger(trace)
            )
            continue
        trace.append(TraceStep(model=raw, reasoning=reasoning))
        turn = ReviewVerdict.from_dict(parsed_dict)
        if turn.complete:
            return replace(turn, raw=raw, trace=tuple(trace), prompt=base_prompt, final_prompt=user)
        user += (
            "\n\n[your previous answer] "
            + raw
            + "\n\nThat was neither a tool call nor the complete verdict. Keep the reasoning "
            "above and return the complete verdict JSON now: " + review_prompt.verdict
        )
    # pragma: no cover  # defensive: the bounded loop must conclude
    raise ElicitationError("investigation did not conclude")
