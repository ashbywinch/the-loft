# The document-ingest review — implementation plan (INGEST-PLAN)

Status: agreed direction (user). Mechanics for
`docs/PRD/INGEST-PRD.md`; the requirements doc is authoritative. Each slice
lands with its evals (the flow-per-phase shape of `tests/test_evals.py`),
and no eval covers another's ground.
Implementation status: Slice 1 landed (2026-12-02) — the claim model is
`loft/review/`, the identification surface walks one claim at a time, and
`worker/evals/eval_claims.ts` covers the walk. Slices 2–6 are unbuilt.

## The object model (the whole shape, built slice by slice)

```python
@dataclass
class Evidence:
    """What makes a claim exist — the document's own words, or the
    family's own words for something they raised."""
    kind: Literal["document", "family"]
    item_id: str | None      # the document, when kind == "document"
    quote: str               # the direct quote that asserts the claim

@dataclass
class Assertion:
    """What the claim asserts — any piece of data the store can hold."""
    kind: Literal["existence", "fact", "relation", "event", "story"]
    subject: EntityRef | None        # the entity the fact/relation attaches to
    predicate: str | None            # "was a doctor", "was married in…"
    objects: tuple[EntityRef, ...]   # the other entities the assertion references

@dataclass
class Claim:
    id: str
    assertion: Assertion
    source: Evidence
    phase: ClaimPhase                # identity | disposition | population | closed
    identification: Identification | None   # may arrive pre-answered
    disposition: Disposition | None         # may arrive pre-answered (first-hand)
    details: tuple[Detail, ...] | None      # the population output

    def next_question(self) -> str | None:
        """Ask the current phase's question — never one already answered.
        The flow's one rule."""

@dataclass
class Identification:
    kind: Literal["resolved", "described", "unresolved"]
    record_id: str | None
    description: str | None

@dataclass
class Disposition:
    decision: Literal["attested", "estimated", "pending", "excluded"]
    basis: DecisionBasis | None   # the family's words, verbatim
```

The conversation is the queue: `claims: list[Claim]` + `current`. The
queue is **depth-first** (user: "we should finish bottoming
out the current claim but then go through Bill and his marriage right
after that"): a claim's fan-out — the claims its resolution surfaces —
is worked immediately after the current claim, before the next
pre-existing claim. The discovered claims push onto the front of the
queue (a stack); the seeded document claims follow behind. The existing
`Session`/`Attempt`/`Message` in `loft/records/records.py` stays the
transcript; these classes are the flow.

## Slice 1 — the claim model + identity-first walk

**Landed 2026-12-02.**

- `Claim`/`Evidence`/`Assertion`/`Identification`/`Disposition` live in
  `loft/review/` — a package, one class per file (the family's auxiliary
  records are `EntityRef`, `Detail`, and the queue `ClaimQueue`). Slice 1's
  "domain nouns decision" resolved to the package: the claim family is large
  enough to be its own family, and the identification surface is its first
  consumer. The claim's `Identification` answers one claim's identity
  question; the stage-7 reading stays
  `pipeline.identification.Identification` — the two share the word and not
  the meaning.
- `Claim.next_question()`: identity → disposition → population → closed. The
  phase is the claim's state (a pre-answered claim arrives at the phase its
  answers reached); the question methods are the walk's one copy, and
  `questions()` serves them to a surface so the app never re-words the
  conversation.
- The app's walk re-wires: `#/identify/<item>` asks **identity first**
  ("Who is {name}?" + the surfacing quote — "What is {place}?" for places),
  then disposition ("Should {name} be recorded? The document says:
  {quote}") with the consequences named — record as a fact, record as a
  guess (the family's own words as the reason), leave for later, delete —
  replacing the four-buttons-at-once form. A typed answer at the identity
  question is the family's description (and becomes the guess's words); "I
  don't know" proceeds to disposition. The population question is Slice 5's;
  the surface closes each claim at its disposition and says what changed.
- The surfacing quote: `worker/src/identify/surfacing.ts` selects the
  document's own line naming the subject — page-marker-robust, a routing
  header its own unit ("From: Aria & Jack Barlow" is the evidence Aria
  exists). The model's suggested quote is a **hint**, used only when it is a
  verbatim line; a paraphrase is discarded, and a name the transcription does
  not contain is not proposed — the machine's note is never evidence.
- Evals: `worker/evals/eval_claims.ts` — one identification read, seven
  conditions over the claims it builds (identity first; disposition only
  after identity; the unresolved path reaches disposition; the evidence is
  the document's own line; the AI note demoted; the header evidence; every
  mentioned name claimed). Run once with `make evals` (vitest, alongside the Worker review evals).

`ClaimQueue` is the conversation: the current claim first, the seeded
document claims behind it, and a claim's fan-out pushed to the front
(depth-first) — Slice 3's discovery is the first producer of that push. The
transcript type stays `Session`/`Attempt`/`Message`; the surface renders
each question and the server's receipt once, and resuming needs no new state
(the walk starts at the first mention still `proposed`). The persisted
transcript (R7) remains with Slices 2–3, as `WORK-PLAN.md` §2 states.

## Slice 2 — the identity answer persisted; embedded attestation skips

- An unresolved identification proceeds to disposition — Slice 1's surface
  already routes it there, with the document's quote attesting existence and
  the user choosing add / leave / exclude. What remains is persisting the
  identity answer (the described or unresolved state on the claim).
- A claim whose identity and disposition arrived with the family's own
  first-hand words is pre-answered: `next_question()` skips the answered
  phases ("I went to work with my mum, she was a tree surgeon" — no
  identity or disposition question for mum's existence/occupation).
- Evals: the unresolved-to-disposition flow; the embedded-attestation
  skip flow.

## Slice 3 — discovery (the queue grows)

- New entities the family mentions during the conversation join the queue
  as claims (source: the family's words), pre-answered to the degree the
  words attest them.
- An unfinished memory from the browse (PRD §9 F10) resumes here: its
  story's population continues, and the identities it surfaces join the
  queue as claims — the conversation structure is the same as a
  document's (§19 req 11: the same queue, the same walk).
- The walk never loses a mention; closure cannot happen while a
  discovered claim is unresolved.
- Evals: a mention mid-conversation produces a new claim; the discovered
  claim's phase state matches what the words attested.

## Slice 4 — compound-claim decomposition

- "They were married in the village church" decomposes: the marriage event
  claim + the church's existence claim; each raises its own questions
  (where exactly, when).
- A fact claim ("Bill was a doctor") presupposes its subject's existence —
  the subject's identity claim precedes the fact's disposition.
- Evals: the decomposition produces the component claims; the ordering.

## Slice 5 — population (the page-filling phase)

- "What do you remember about {name}?" — the facts, dates, relations and
  story that fill the page (the user's non-goal, now in scope).
- The details are recorded verbatim, attributed to the narrator.
- Evals: a populated claim's details fill the page shape.

## Slice 6 — closure + the completeness check

- The walk closes only when every claim is resolved (populated or
  explicitly excluded).
- The completeness check: no mentioned entity is left unclaimed; nothing
  unendorsed is recorded.
- Evals: the closure conditions; a stranded claim keeps the walk open.

## Dependencies and notes

- Slice 1 has landed (the claim model, the identity-first surface walk and
  the surfacing-quote selection). Slices 2–4 extend the phase machine; 5–6
  complete it.
- Every slice's evals follow the flow-per-phase shape: one run per flow,
  cached outputs, independent condition tests (testing-standards
  Definitions).
