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

from loft.archive.memory import ElicitationError
from loft.pipeline.model.ai_client import AIClientError, json_object
from loft.pipeline.prompt_text import fill_prompt
from loft.pipeline.review.item_hit import ItemHit
from loft.pipeline.review.item_search import ItemSearch
from loft.pipeline.review.message import render_history
from loft.pipeline.review.person_hit import PersonHit
from loft.pipeline.review.person_id_args import PersonIdArgs
from loft.pipeline.review.person_summary import PersonSummary
from loft.pipeline.review.prompt import ReviewPrompts
from loft.pipeline.review.search_query_args import SearchQueryArgs
from loft.pipeline.review.tool_error import ToolError
from loft.pipeline.review.tool_note import ToolNote
from loft.pipeline.review.trace_step import TraceStep
from loft.pipeline.review.verdict import ReviewVerdict
from loft.records.decision_basis import DecisionBasis
from loft.records.records import Message, Person, ReviewContext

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
    prompts = ReviewPrompts.load()
    lines = [prompts.facts_people]
    for p in facts.people:
        bits = fill_prompt(prompts.facts_person, id=str(p.id), name=p.name)
        # proposed/estimated are guesses, never attested facts — the people
        # table handed to the review still holds the proposed person under
        # review, so their import relation must be marked, or the
        # contradiction check treats the guess as attested (the
        # never-an-unverified-import-guess rule)
        if p.status != "confirmed":
            bits += fill_prompt(prompts.facts_status, status=str(p.status))
        if p.dob:
            bits += fill_prompt(prompts.facts_born, date=str(p.dob.date))
        if p.dod:
            bits += fill_prompt(prompts.facts_died, date=str(p.dod.date))
        if p.relation:
            bits += fill_prompt(prompts.facts_relation, relation=p.relation)
        lines.append(bits)
    lines.append(prompts.facts_items)
    for it in facts.items:
        story = (it.get("story") or it.get("transcription") or "").strip()
        if story:
            # Rule L: a draft transcription is marked — the model must
            # know which texts are unverified so it never quotes one as
            # the document's own words
            draft = prompts.facts_draft if it.get("transcription_status") == "draft" else ""
            lines.append(
                fill_prompt(
                    prompts.facts_item,
                    id=str(it.get("id", "")),
                    title=str(it.get("title", "")),
                    draft=draft,
                    story=story[:200],
                )
            )
    return "\n".join(lines)


def facts_ledger(trace: Sequence[TraceStep], limit: int = 400) -> str:
    """The deduplicated facts ledger — one line per (tool, args), last
    value wins — placed at the END of the prompt so the model consults
    what it already gathered instead of re-deriving or re-querying it.
    The analysis-paralysis stall circles on exactly that: the model
    re-reads tool results buried in the growing transcript and debates
    further queries (arXiv:2502.08235's Analysis Paralysis; the
    deduplicated-ledger fix from the tool-loop practice literature).
    Each line truncates to ``limit`` characters; the full result stays
    in the transcript above."""
    prompts = ReviewPrompts.load()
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
        lines[(step.tool, args)] = fill_prompt(prompts.facts_ledger_line, tool=step.tool, args=args, result=result)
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

    def __init__(self, facts: ReviewContext, search: ItemSearch | None = None) -> None:
        self._facts: ReviewContext = facts
        self._search: ItemSearch = search or ItemSearch.of(facts.items)
        self._items_by_id: dict[str, dict[str, Any]] = {str(item["id"]): item for item in facts.items}
        self._prompts: ReviewPrompts = ReviewPrompts.load()

    def run(self, tool: str, args: ToolArgs | None) -> ToolResult:
        """One tool call — the tool's own method with its own argument
        record, or the error result for a tool this harness does not have
        (the model's mistake, never a crash)."""
        if args is None or tool not in self._TOOLS:
            return ToolError(fill_prompt(self._prompts.tool_unknown, tool=tool))
        return getattr(self, tool)(args)

    def search_people(self, args: SearchQueryArgs) -> ToolResult:
        if not args.query:
            return ToolError(self._prompts.tool_query_required)
        hits: list[ToolEntry] = [
            PersonHit(id=p.id, name=p.name, relation=p.relation)
            for p in self._facts.people
            if args.query in p.name.lower() or args.query in (p.relation or "").lower()
        ]
        return hits[:10] or ToolNote(self._prompts.tool_no_matches)

    def person(self, args: PersonIdArgs) -> ToolResult:
        p = next((x for x in self._facts.people if x.id == args.id), None)
        return (
            PersonSummary(id=p.id, name=p.name, relation=p.relation, status=p.status)
            if p
            else ToolError(fill_prompt(self._prompts.tool_no_person, id=args.id))
        )

    def relationships(self, args: PersonIdArgs) -> ToolResult:
        edges: list[ToolEntry] = [
            edge for edge in self._facts.relationships if edge.get("a") == args.id or edge.get("b") == args.id
        ]
        return edges or ToolNote(self._prompts.tool_no_relationships)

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
        return results or ToolNote(self._prompts.tool_no_attested)

    def search_items(self, args: SearchQueryArgs) -> ToolResult:
        """The recorded items whose text mentions every query word — follow a
        place or an event the reviewer brings up (a visit, a town, a death)."""
        if not args.query:
            return ToolError(self._prompts.tool_query_required)
        terms = ItemSearch.terms(args.query)
        if not terms:
            return ToolError(self._prompts.tool_no_searchable_words)
        ids = self._search.search_terms(terms, limit=5)
        if not ids:
            return ToolNote(fill_prompt(self._prompts.tool_no_search_hits, terms=", ".join(terms)))
        hits: list[ToolEntry] = []
        for item_id in ids:
            it = self._items_by_id.get(item_id)
            if it is None:
                continue
            text = it.get("story") or it.get("transcription") or ""
            hits.append(
                ItemHit(
                    id=it["id"],
                    title=it["title"],
                    draft=it.get("transcription_status") == "draft",
                    # the same words the index matched: a quote names the sentence that matched
                    quotes=tuple(_relevant_sentences(text, terms)),
                )
            )
        return hits


# lucidlint: ignore record-shape the result is the model's free-form JSON wire; record values expose to_dict here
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


def run_tool(tool: str, args: ToolArgs | None, facts: ReviewContext, search: ItemSearch | None = None) -> ToolResult:
    """The read-only tool harness — the model can look things up but never
    change them: the model digs up the existing situation, never edits it.
    ``args`` is the tool's own argument record — None for a tool the harness
    does not have, answered with the error result. ``search`` is the item
    index the investigation builds once; a direct call builds its own. Public
    and documented so the tests exercise the real harness, never a private
    symbol."""
    return _ReviewTools(facts, search).run(tool, args)


def confirmation_message(name: str, decision: str, basis: DecisionBasis | None) -> str:
    """The assistant's rendered confirmation — the receipt the family sees,
    in the genealogist's voice, naming the consequence (the vocabulary is
    the family's, never the statuses': fact / guess / left for later /
    delete — user)."""
    prompts = ReviewPrompts.load()
    if decision == "attested":
        return fill_prompt(prompts.confirmation_attested, name=name)
    if decision == "estimated":
        text = (basis.text if basis else "") or prompts.default_guess
        return fill_prompt(prompts.confirmation_estimated, name=name, text=text)
    if decision == "delete":
        return fill_prompt(prompts.confirmation_delete, name=name)
    return fill_prompt(prompts.confirmation_pending, name=name)


def steer_message(person: Person, note: str) -> str:
    """The off-topic steer — the genealogist's words, never the model's
    internal note."""
    prompts = ReviewPrompts.load()
    return fill_prompt(
        prompts.steer,
        note=note or prompts.steer_topic,
        name=person.name,
    )


def review_message(result: ReviewVerdict, person: Person) -> str:
    """The assistant's line for this verdict: contradiction first, then the
    off-topic steer, else the verdict's own rendered words."""
    prompts = ReviewPrompts.load()
    if result.contradiction.found == "true":
        return fill_prompt(prompts.contradiction_reply, detail=result.contradiction.detail)
    if result.relevant == "false":
        return steer_message(person, result.note)
    return result.rendered().strip() or prompts.reply_fallback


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
    prompts = ReviewPrompts.load()
    raw = client.chat(prompt, user, reasoning=True)
    deliberation = getattr(client, "last_reasoning", None)
    if deliberation is None:
        # the seam declares the property, so this client does not meet it: say so
        # rather than treating the turn as deliberate
        logger.warning(prompts.warn_no_deliberation)
    elif deliberation == "":
        logger.warning(prompts.warn_empty_deliberation)
        raw = client.chat(prompt, user, reasoning=True)
    return raw


class Investigation:
    """The tool-using review's budget and its read-only tools' description."""

    MAX_STEPS = 6  # the digs plus room for a verdict correction
    VERDICT_AND_CORRECTION_TURNS = 3  # the loop's turns beyond the digs: the verdict, a correction, and slack
    MAX_TOOL_CALLS = 4  # the investigation's tool-call budget before the model must conclude

    PROMPTS = ReviewPrompts.load()
    DECISIONS = PROMPTS.decisions
    TOOLS_DESC = PROMPTS.tools


def _claim(person: Person) -> str:
    """The app's question about the document under review, with the record's
    own relation language when it has one — the model echoes the claim's
    words, so the wording is family language, never the system's."""
    # The claim is the APP's question about the document the family uploaded:
    # the app has read it and is checking what it says. "The family is
    # checking" would read as the family asking, and a statement about the
    # document's own subject — a death in the war — would look like a
    # different question entirely.
    prompts = ReviewPrompts.load()
    claim = fill_prompt(prompts.claim_base, name=person.name)
    if person.relation:
        # family language, never the system's — the model echoes the claim's
        # own words, and the persona rule forbids 'the import'/'proposes'/
        # 'link' (the prompt must not model the jargon it forbids)
        claim += fill_prompt(prompts.claim_relation, relation=person.relation)
    return claim


def _review_user(*, who: str, claim: str, facts: ReviewContext, conversation: str) -> str:
    """The investigator's user turn: who is reviewing, the claim, the attested
    facts, the four decisions, the tools, and the conversation last (the
    prompt-cache prefix is the previous prompt's exact text)."""
    prompts = ReviewPrompts.load()
    return "\n\n".join(
        [
            fill_prompt(prompts.reviewer, who=who or "unknown"),
            # the conversation's frame: the family uploaded a document, the app
            # read it, and it is the app that is checking
            prompts.uploaded_document,
            fill_prompt(prompts.claim_line, claim=claim),
            fill_prompt(prompts.known_family, facts=_known_facts(facts)),
            prompts.decisions,
            prompts.question_rule,
            prompts.new_statement_rule,
            Investigation.TOOLS_DESC,
            # the conversation — the growing part — sits LAST so the
            # previous prompt's exact text is this prompt's prefix (the
            # prompt-cache reuses it). The family's latest line is part of
            # the same render: a message that re-answers an earlier
            # question is seen in the whole arc.
            fill_prompt(prompts.conversation, conversation=conversation),
        ]
    )


@dataclass(frozen=True)
class ReviewPrompt:
    """The investigator's static prompt and the verdict schema it must return."""

    system: str
    verdict: str


def review_prompt() -> ReviewPrompt:
    """The investigator's static prompt and verdict schema from the shared text."""
    texts = ReviewPrompts.load()
    return ReviewPrompt(texts.system, texts.verdict)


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
    prompts = ReviewPrompts.load()
    if not text:
        raise ElicitationError(prompts.no_answer)
    claim = _claim(person)
    # the conversation renders uniformly and sits LAST in the prompt — the
    # static part comes first, so the previous prompt's exact text is the
    # current prompt's prefix (the model's prompt-cache reuses it)
    conversation = render_history(history + (Message(role="user", text=text, when=""),))
    user = _review_user(who=who, claim=claim, facts=facts, conversation=conversation)
    prompt = review_prompt()
    tool_calls = 0
    trace: list[TraceStep] = []
    # the item index is built once for the whole investigation; the model's
    # tool calls search the same items
    search = ItemSearch.of(facts.items)
    # the stable prompt — the static plus the conversation before the
    # loop's tool dynamics — is the caching prefix: the next call's stable
    # prompt starts with this one (the tool results are logged in the
    # trace, not in the prefix)
    base_prompt = user
    for _ in range(
        Investigation.MAX_STEPS + Investigation.VERDICT_AND_CORRECTION_TURNS
    ):  # the digs, plus the verdict and a correction
        try:
            raw = _deliberated(client, prompt.system, user)
            parsed = json_object(raw)
        except AIClientError as e:
            raise ElicitationError(fill_prompt(prompts.investigation_failed, error=str(e))) from e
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
                user += fill_prompt(prompts.previous_answer, answer=raw) + prompts.over_budget
                continue
            raw_args = parsed_dict.get("args")
            wire_args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
            args = _tool_args(tool, wire_args)
            wire = _wire_result(run_tool(tool, args, facts, search=search))
            trace.append(TraceStep(model=raw, reasoning=reasoning, tool=tool, args=wire_args, result=wire))
            user += fill_prompt(prompts.tool_result, tool=tool, result=repr(wire))
            # the facts ledger sits LAST — the most salient position — and
            # is deduplicated/last-value-wins: the model consults what it
            # has instead of re-deriving it or debating further queries
            user += fill_prompt(prompts.facts_ledger, ledger=facts_ledger(trace))
            continue
        trace.append(TraceStep(model=raw, reasoning=reasoning))
        turn = ReviewVerdict.from_dict(parsed_dict)
        if turn.complete:
            return replace(turn, raw=raw, trace=tuple(trace), prompt=base_prompt, final_prompt=user)
        user += fill_prompt(prompts.previous_answer, answer=raw) + fill_prompt(
            prompts.correction, verdict=prompt.verdict
        )
    # pragma: no cover  # defensive: the bounded loop must conclude
    raise ElicitationError(prompts.investigation_inconclusive)
