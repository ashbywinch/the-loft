# The rewrite plan — the database as the system of record

**Status:** v0.8 — A0–A8, B1–B8, C1–C4 and C5a–C5d landed. B7-ii's code landed; its
flip is an operator run (`rewrite-flip-runbook.md`) and has not been run, so
the file tree is still the read source and the work tree is export-only. The
B6a split (adoption first, because every later stage needs the page row) and
the B7 split (the read views and parity before the flip) are in the table.
Change a row's State to its PR when it lands.
**PR:** #89 carries A0/A1 and the boot-path fixes as one review unit (the
user's call); the ladder's one-increment-per-PR rule applies to later
increments.
**Date:** 2026-11-09.
**Companion:** `docs/TECHSPEC.md` v1.0 is the target. `docs/PLAN/PLAN.md` is
the product backlog. `docs/PLAN/WORK-PLAN.md` is the active subset. This file
owns the **order**; it links to the target and never restates it.
**Length note:** the ladder runs past the 150–200 line ceiling — the increment
table is the artifact, and splitting it would scatter the order. The
per-suite detail is `test-port-ledger.md`.

## Reuse verdict

- `PLAN.md` — keep the **feature inventory, value order and slice acceptance**;
  its sequencing assumes the file store and is superseded by this file.
- `WORK-PLAN.md` §5 — keep as the **acceptance corpus** for Phase A/B: the
  dates, status, human-archive, live-store, remote and app test groups.
- `TECHSPEC/11-migration.md` — the **import mechanics** (order, idempotency,
  verification, cutover) are Phase A and the final cutover (E3).
- `TECHSPEC/10-spikes.md` — the **gates**; each milestone names the ones it
  must pass.
- `pipeline-stages-plan.md`, `INGEST-PLAN.md`, `segment-review-stories.md` —
  designs for behaviour that moves onto the DB; re-point their seams, do not
  re-design.

There is no existing rewrite plan. `PLAN.md` is a product plan, and
`WORK-PLAN.md` §5 is a list of test names.

## What counts as progress

Real progress is a capability the family can use, a named risk retired, or a
guarantee that moves from convention to enforcement. It is **not** a table
with no importer, a store no surface reads, tests against fixtures, a package
move, or a percentage measured in layers.

Scaffolding is allowed only when the next increment in the same phase uses it.
Scaffolding is never called a milestone.

**The product-works check — every increment, no exception:**

- `make test` green (lint + typecheck + pytest + vitest), including every
  ported test for the surfaces the increment touches
  (`docs/PLAN/test-port-ledger.md`).
- `make serve` on the real archive, and the walk in `docs/review-surface.md`:
  Home, Timeline, an item lens, a person page, search, the review hub, the row
  surface, the import chat.
- From B1, the archive files change only through the exporter; before that,
  only the current writers touch them, and no increment leaves them
  half-written.
- The no-PII guard passes.

One increment = one PR, one revert. If it cannot be reviewed in a day, split
it. The test port is part of the increment, never a follow-up.

## Test first, port first

Every increment starts with its tests failing: the acceptance cell is the
test list, and a green suite without those tests is not the gate.

When an increment moves a surface, it **ports that surface's existing tests
before writing any new test for it**:

1. **Port** — the old tests define the user requirement; they move to the new
   framework and run red until the new implementation exists.
2. **Add** — the target's new tests (the acceptance cell), also red.
3. **Implement** — until both are green.
4. **Extend** — only now ask whether extra tests are needed.

A test is never deleted because the mechanism it tested disappears. It is
replaced by the same scenario in the new home; `test-port-ledger.md` records
the mapping, and the old suite keeps running until E2. Coverage of a user
requirement never goes backwards.

**Authority.** The file tree is the source of truth until B7. The DB is not
eligible to be authoritative until A7 (the import verifies) and A8 (the
export and rebuild verify); it becomes authoritative at B7. Nothing deletes
the old tree: the code stops writing it at B7, and it stays the rollback until
E3.

## The ladder

### A — the DB holds the archive

No caller moves. The tree is read-only to this work; the DB is a copy. The
product works because nothing it uses changes. A0–A6 are the build-up; A7 and
A8 are the progress.

The new code lives in `loft/` from A0 because the architecture rule needs one
SQL package; **moving the existing packages waits for E1**. The move and the
storage rewrite are separate changes.

Each importer's tests land failing first; the existing archive and records
tests are the oracle and stay green throughout.

| ID | Increment | Acceptance | Gate | State |
|---|---|---|---|---|
| A0 | Move the CLI wrapper to `scripts/loft` and create the `loft/` package; the port ledger lists every current suite | every command still runs; no doc or Makefile reference to the old path; no suite is unclassified in the ledger; `make test` | — | done (2026-11-09; branch `docs/live-system-schema`) |
| A1 | `loft/live/` opens the DB; the migration runner applies `schema/truth.sql` + `projections.sql`; `loft db init`, `loft verify --schema`; the architecture test makes `sqlite3` legal only under `loft/live/` | empty → init → verify; UPDATE, DELETE and a duplicate INSERT abort; a reopened connection has the pragmas; runs on a temp `LOFT_DB_PATH` in CI | 18.12.1 | done (2026-11-09; branch `docs/live-system-schema`) |
| A2 | Events, content and one change: the frozen hash list with `prev_hash`, create-if-absent blobs, `Change`, the `person` projection, `rebuild person`, `MemoryLiveStore` | one write = one event + one row; the chain verifies; a duplicate `command/applied` aborts; a blob round-trips; drop + replay the person projection; the same suite on both stores | 18.12.3; 19.10.1–3 | done (#92) |
| A3 | Import the identity tables; the old statuses map to disposition + basis + confidence and the old dates to `DateValue` (`WORK-PLAN.md` §5) | a verified backup marker exists (`11` §Preconditions); on the real archive: counts and a field-by-field compare match; the dry-run writes nothing; a re-run is a no-op; five people read back through the new store | `11` §What maps | done (#93) |
| A4 | Import items, content, refs and assets | counts, versions, refs, bytes; ten items compared field by field; every content sha verifies; the sample export carries the same facts in the new shape | `11` §What maps | done (#94) |
| A5 | Import `imports.json` and the review sessions | counts per session; message order; decision mapping; a sample session replays; no message lost or duplicated | `11` §What maps | done (#95) |
| A6 | Import the pipeline state — registry, work files, readings, rows, documents | page and row counts; every reading sha matches its bytes; a sample page's rows equal the work file; the document boundaries equal the registry's; a re-run is a no-op | `11` §What maps | done (#96) |
| A7 | **Milestone A — the verification gate.** `loft migrate --verify` implements `11` §Verification; `loft rebuild` replays every projection; run it on the big disk | counts; versions; bytes; records; 10 items / 5 people / 5 documents; **rebuild equality**; the old tree byte-identical; the dry-run's list equals the executed operations; the run resumes after a kill | 18.12.3, 18.12.13 | done (#97) |
| A8 | **Milestone B — the exporter and the operational backup.** The human archive document leg and image leg references; the backup; `loft export`, `loft backup`; a fresh DB rebuilt from the backup | every browsable record in the export; `sha256sum -c`; the backup rebuilds an equal DB; the 2060 walkthrough; the export writes a scratch path, never the live tree | 18.12.4, 18.12.8, 18.12.19 | done (#98) |

After A8 the rewrite has real progress: the DB holds the archive, the archive
can be rebuilt from it, and a verified backup exists. The product is still on
files.

### B — the DB becomes the writer, surface by surface

The tree stays the **read** source; the DB becomes the **write** source one
surface at a time. After each flip the **compatibility exporter** rewrites
that surface's files, so the old readers see no difference. Each flip starts
with an import of that surface's records not yet in the DB, and the importer
never regresses a newer DB record; each ends with a file diff on a real sample
plus the walk. A short read-only freeze covers the flip window; the worker
pauses. The compatibility export runs synchronously with the write until B7,
because the old readers still read the old-shape tree; from B7 the target
exporter writes the new human archive and the nightly job takes over.

Each flip ports its surface's existing tests first (the ledger row), then adds
the new tests; the old and the new pass together before the flip.

| ID | Increment | Acceptance | Gate | State |
|---|---|---|---|---|
| B1 | Identities write through the service (`Change`): confirm, resolve, reject, promote, merge; the compatibility exporter writes `people.json` (its `relationships` included — the old readers' shape), `places.json`, `orgs.json`, `themes.json`. The standalone `relationships.json` is the target human archive's (A8), not the old tree's | one confirm = one change + its events + rows; the exported tables diff equal to the old format on a real sample; a re-import is a no-op; the walk | 19.10.1 | done (#100) |
| B2 | Items, content and document agreement write through the service; the exporter writes `assets/<id>/item.json`, `transcription.txt`, `story.txt` | a save, delete and agreement each write one change; the exported sidecar equals the old shape; the item lens and the review surface work | 19.10.1 | done (#107) |
| B3a | Review sessions write through the service: ensure, start a walk, messages, decisions, the completion rule; the exporter writes `imports.json` | a review turn persists; the transcript (with the thinking) and decisions read back; the imported `imports` state stays consistent; the chat surface works | `08` §19.4 | done (#109) |
| B3b | The proposed queue writes through the service: propose, promote, reject; the exporter writes/removes `proposed/people|places/<id>.json` | an identify or story-capture proposal persists; promote/reject updates the old queue; the identify and capture surfaces work | `08` §19.4 | done (#113) |
| B4a | The page's drawn row correction and row check write through the service: the correction blob (`row_adjustments`) and the page's revision; the exporter writes `row-adjustments.json` and `rows-adjusted.json` | a drawn correction and a no-lines check each write one change; the exported files equal the old writer's on a real page; the row screen works | `08` §19.4 | done (#116) |
| B4b-i | The reviewer's rotation writes through the service: `pages.rotation` and the remapped reading blob in one change; the exporter writes `<page>.rows.json` and `<page>.words.json` and drops the invalidated correction files | a rotate writes one change (a no-op intent writes none); the exported reading and words equal the old writer's (the revision is the page's, the staleness signal); the review surface works | `08` §19.4 | done (#206) |
| B4b-ii | The re-read request's page job state writes through the service: a `jobs` row (`running`/`done`/`failed`), the exporter writes the batch's `.jobs.json` | a re-read's start, completion and failure each write one change; the exported `.jobs.json` equals the old writer's; a restart demotes a stale running job to failed | `08` §19.4 | done (#207) |
| B5 | Story and memory capture writes through the service; the exporter writes `story.txt` | `#/add-memory` assess + save persists; the exported story is the confirmed text; the walk | `docs/PRD/MEMORIES.md` | done (#209) |
| B6a-i | Adoption writes the batch, its scans and its pages through the service, one change per pile; the registry record still carries the boundaries until B6d | a new pile's rows exist before any stage runs; a re-run is a no-op; a changed pile resets only the pages whose bytes changed; `loft work` catches a fresh database up | `04` §17.8.1 | done (#211) |
| B6a-ii | Classify and orient write through the service; the exporter writes the work files the next stage reads | a scan runs classify + orient; the DB rows and the work files agree; the review hub sees the page | `04` §17.8.1 | done (#212) |
| B6b | Read, rows and the reading blob write through the service | a page read lands as `readings` + `page_rows` + the blob; the draft rows equal the work file; a re-read resumes | `04` §17.8.1 | done (#214) |
| B6c | Transcribe writes through the service | every row has text; the draft document equals the old draft; the row surface renders it | `04` §17.8.1 | covered by B6b (#214) |
| B6d | Group writes through the service (documents and page links) | the document boundaries equal the registry's; the review hub lists the documents; a re-run is a no-op | `04` §17.8.1 | done (#216) |
| B6e | The review's document confirmation writes through the service: the confirmed/rejected document (status, item, text, facts) is one `Change`; the exporter writes the registry record from the documents | an agreed document's row matches its item and the registry boundary; a rejection clears the item and text; the hub reads the same status | `08` §19.4 | done (#217) |
| B7-i | The read views over the live store and the parity command behind a read flag: the published JSON is derived from the database and diffed against the file archive on the real archive | parity reports zero differences; every published file is equal; nothing user-facing changes | 19.10.4 | done (#218, #219) |
| B7-ii | **Milestone C — the flip.** The service reads the DB behind the flag; every read route and the published JSON switch; `publish` reads the DB; the old-shape tree is frozen read-only as the rollback; the order is `rewrite-flip-runbook.md` | the walk on the DB; the published JSON is semantically equal; rollback is the flag; the exporter writes the new human archive | 19.10.4–6 | code done (#220, #221); the flip is not run |
| B8 | The pipeline reads its stage state from the DB; the work tree becomes export-only; `loft work` resumes from rows | a killed pass resumes from the rows; no stage reads a work file; the reconciler's completion is the row; the pipeline run is unchanged from outside | 18.12.10; spike 31 | done (#224) |

B1 flipped the identity **tables** — the review determination, the
identification pass's proposed records and its stage-8 determinations write
through the service, and the compatibility exporter rewrites the old tables
after each write. The item half of an identification and the `proposed/`
queue files stayed on the old path; the review route catches the DB up from
the old tree before each decision, so a proposal the old path wrote is never
lost and a newer DB record is never regressed.

B2 closes the item half: the save, tombstone and document agreement are one
`Change` each, and the item compatibility exporter replays every version's
sidecar and content files into the old tree (a missing version is replayed
from the event log, so a crash leaves no gap). B3a flips the review session:
a walk, a message and a decision are one `Change` each, and the exporter
rebuilds the old `imports.json` (thinking text restored from its content sha).
B3b closes the queue: a proposal is a `proposed` row (one `Change`) and the
exporter writes its old queue file; a promote keeps the file (the old queue is
append-only) and a reject, or a deleted row, removes it. B4a flips the row
correction: the drawn lines are a `Change` (a content-addressed blob, the
page's revision advanced), and the exporter derives the corrected rows from
the reading plus that blob, so the two work files stay byte-identical. B4b-i
flips the rotation: the page's applied orientation and its remapped reading
are one `Change`, and the exporter writes the reading and words the review
surface reads (the file's revision is the page's — the staleness signal the
old writer's read-stage number could not carry). B4b-ii flips the re-read's
job state: a `jobs` row is opened on the request and closed on the result,
and the exporter writes the batch's `.jobs.json` from the latest row per
page; a restart demotes a running row to failed and the file follows. B5 is
verified rather than newly written — the capture's assess/save already went
through the service with B2's item writes and B3b's proposed queue — so this
increment is the end-to-end walk: the assessor reads the account, the draft
save writes, the confirmed save of the same story supersedes it, and the
exported `story-2.txt` is the confirmed text. B6a-i flips adoption: one `Change`
writes the batch, a scan per page image and a page row per page, so classify
has a row to update; a re-run writes nothing, a pile whose bytes changed resets
only the pages that changed, and `loft work` replays the registry into a fresh
database. B6a-ii writes the classifier's category and the orient pass's
rotation through the service, with `classify.json` exported from the rows and
the rotation recorded before the turned image. B6b writes the read's blob, its
rows and its revision, and exports `rows.json`, `words.json` and the page text;
B6c has no work of its own — the row text lands with the read. B6d flips the
grouping: the scorer's plan is one `Change`, a dropped document is tombstoned
(a `deleted` event and a row every read filters), and `boundaries.json` plus the
registry record are exported from the live documents. B6e flips the review's
confirmation: the confirmed or rejected document (status, item, text, facts) is
one `Change`, and the registry record follows from the documents. The B6 flips
now run from adoption to the agreed item for row-read pages; the direct reads
(printed, forms) keep their file path until those pages are read as rows.

After B7 the DB is the system of record. B8 removes the last reader of the
work tree: the stage gap checks and the read stage's inputs come from the rows,
a direct read's provenance is the reading's `box_source`, and a content-changed
pile restarts its pages' stage state and tombstones the draft documents while the
confirmed ones stay.

### C — the target's live capabilities

These add capability or move a guarantee from convention to enforcement. Each
leaves the walk green. Each increment ports the existing tests for the
capability it changes first.

| ID | Increment | Acceptance | Gate | State |
|---|---|---|---|---|
| C1 | Claims and the review queue: import today's open queues, the hub reads `claims`, reopen creates one, resolving one closes it; an unfinished memory and an integrity finding are claims | every open item in today's queues has a claim; resolving every claim closes the queue; a reopen creates a new one; the hub counts match | 18.12.22 | done (#227) |
| C2 | `jobs` with leases and attempts; the reconciler over rows; fail-loud; a killed pass returns to pending | a job survives a restart; a lease decides a live worker; a failed pass is visible and retried | 18.12.10; 19.10.3; `03` §16.14.2 | done (#228) |
| C3 | FTS5 search off the write lock; the published search index; parity with today's search | a query set returns the same hits; a write never waits for the index; the index rebuilds | 18.12.9, 18.12.18 | done (#229) |
| C4 | **Milestone D — the nightly job.** Export + backup + retention tiers + `last_verified_export_at`; the banner after missed nights; the monthly restore drill | the drill restores the newest and the oldest retained dump; the banner appears; an unchanged export writes nothing | 18.12.4–5, 18.12.19; 17.12.5 | done (#230) |
| C5a | `loft withdraw --change` over the identity and item records: a record the change created is tombstoned, an edited one is restored from the payload before it, a later edit to a field the restore would overwrite is listed in `needs_attention` and refused without `--force`; the compensation events and the withdrawal marker are one change, and the old-shape identity and item exports follow | a withdrawn create is gone from every read; a withdrawn edit is back; a conflicting later edit refuses and names the field; `--force` restores it and records the overwrite; the chain and the rebuild equality hold; the exported tables equal the withdrawn state | 18.12.2 | done (#249) |
| C5b | The withdrawal over the pipeline and review records (batch, page, document, session, claim, job) and `--release <build>`: an edited record is restored from the payload before it, a document the change created is tombstoned, and one compensation change covers every change the build made; the work files follow (the batches' `classify.json` and `.jobs.json`, the pages' rows, words and text, the documents' boundaries) | a withdrawn page read is back and its work files match the rows; a withdrawn release's edits are compensated in one change; a created page or batch is refused by name | 18.12.2 | done (#251) |
| C5c | Withdrawing a merge: merging is an identity-family verb (`Collection.merge` for place/org/theme, `People.merge` adding only the edge move) and withdrawing one appends `unmerged`, which drops the alias and restores the record the loser held; a merge with later edits is listed and refused | old refs resolve to the original id again; a withdrawn place or theme merge restores both records and the child rows, a person merge still restores its edge, and the rebuild reproduces it | 18.12.23 | done (#252) |
| C5d | A withdrawn create's dependents: a record a change created and the withdrawal tombstones lists every ref and edge that pointed at it in `needs_attention`. A created page or batch stays refused; the pipeline's content-change path is its recovery | a tombstoned create's dependents are in `needs_attention`; a created page or batch is refused by name and the refusal says where its recovery is | 18.12.23 | done (#255) |
| C5e-i | The store's validity gates: `loft verify --gates` re-hashes every byte-backed content blob, and every confirmed document names an item the store still holds and has not withdrawn (the schema's own CHECK refuses a confirmed document without one) | a flipped content byte is a finding; a confirmed document into a missing or withdrawn item is a finding; a clean store has none | 18.12.6, 18.12.24 | done (#256) |
| C5e-ii | Draft exclusion in the human archive's verify: no proposed or rejected identity, no draft transcript and no thinking blob is exported, while the backup keeps them | the archive's verify is red for a tampered export and green for the real one; the backup holds the draft | 18.12.14 | done (#257) |
| C5e-iii | Projection coverage: every entity kind the store writes has a projector, the rebuild replays the withdrawal markers, and a rebuild refuses a kind it cannot project rather than skipping it | a withdrawal marker survives `rebuild_all`; an event of an unprojected kind fails the rebuild by name | 18.12.17 | done (#258) |
| C5e-iv | Attribution: every event's actor is a person the store holds or one of the reserved machine ids (`pipeline`, `sync`, `import`), and machine work names a reserved id, never a person-shaped label | an event naming an unknown person actor is a finding; the worker's and sync's events carry a reserved id; the human archive holds no account | 18.12.20 | done (#260) |
| C5e-v-i | The reviewer's state is the page's: the page event carries the reviewers' ticks and the insertion links, the projection keeps them in `row_checks`/`page_row_links`, and a rebuild replays them; a tick or placement write leaves the reading and rows alone | a tick and an insertion link come back after `rebuild_all`; two reviewers' ticks are separate; a status-only save and a correction keep them; a restart clears them | 18.12.21 | done (#261) |
| C5e-v-ii | The review surface reads and writes the page's ticks and placements through the service (the draft payload carries them; one request per change), so a device switch restores them | a second browser sees the first reviewer's ticks; two reviewers' ticks are separate on both devices | 18.12.21 | done (#264) |
| C5e-vi | Command outcomes: the command list — pending, applied, parked, rejected — is projected from `command/*` and rebuilt | dropping `commands` and replaying gives the same list | 18.12.15 | done (#262) |
| C6a | The LAN's accounts mirror: `accounts` rows invite an email for a person, link, disable, enable and list through `loft account`; with the live store bound the gate, narrator and `/api/auth/me` use the mirror (the file-archive fallback keeps the configuration list) | an invited account resolves to a person; an uninvited or disabled account gets 403 and a log line | 17.12.9; spike 26 | done (#265) |
| C6b | Server-side sessions: the cookie carries only a signed session id and is HttpOnly, Secure, SameSite=Strict; sessions are short-lived and expiry/revocation are server-side | signing out revokes the cookie at once; an expired session fails | 17.12.9; spike 26 | done (#265) |
| C6c | CSRF and request hardening: a CSRF token on writes, body caps and auth rate limits | a cross-site write without the token is refused; oversized bodies are capped | 17.12.9; spike 26 | done (#266) |
| C6d | The daemon's service token: a bearer token gates the service-to-daemon internal routes | an internal request without the token is refused | 17.12.9; spike 26 | done (#266) |
| C7 | The app reads the date/status model: `date_json` and `date_text` on the timeline and filters; the `estimated` display; the GEDCOM adapter round-trips | every `DateValue` form renders and filters; GEDCOM in and out; the timeline is unchanged for exact dates | spike 33 | done (#267) |
| C8 | The pipeline-in-DB proofs: no work files in the served path; the 50k-page size, write time and backup size; lock-hold; the measurements are recorded in `pipeline-db-measurements.md` | the 50k measurement is recorded; no work file is read on the served path; the lock is never held across a model call or a file write | spike 31; 18.12.10 | done (#268) |

### D — the remote

Prerequisites: a Cloudflare account and domain, an R2 bucket and token, a
Google OAuth client and the AI Gateway. D cannot start without them. The LAN
product keeps working through every D increment; the remote is additive. Each
increment ports the app and API tests it touches first; the app suite is the
oracle.

**One model engine.** Review chat, identify and the remote re-read have one
implementation — the TypeScript modules in `worker/src/review/`,
`worker/src/identify/` and `worker/src/reread/`. The Worker runs them for
remote requests against the published release and D1. The laptop's local
service runs the same bundled modules for LAN requests against live facts and
local sessions through the Node bridge (`worker/src/engine_bridge.ts` built to
`worker/dist/engine_bridge.js`), with the Python model transport supplied as a
callback. The Python modules under `loft/pipeline/identify/` and
`loft/pipeline/review/` are facades and wire records over that shared engine;
there is no second Python copy of the loop, prompt, tools, search, claims or
identification resolution. The LAN service stays the archive writer and
session store, not a second orchestrator. The old Python eval routines remain
deleted; the Worker's TypeScript unit tests and evals are the review oracle,
and the restored Python unit suites exercise the same shared engine through
the facade.

| ID | Increment | Acceptance | Gate | State |
|---|---|---|---|---|
| D1 | Cloudflare D1 accounts, the Worker's Google OAuth flow, the SQLite mirror, the invite flow | an invited account signs in; an uninvited one gets `403` and a log line; the laptop links the person; the LAN uses the mirror | 17.12.9; spike 32 | done (#269) |
| D2 | **Milestone E — the read model.** `Snapshot` from the DB; the dated R2 release (browse + open claims); manifest last; the Worker serves the app from the newest complete release | a partial upload never goes live; a rollback republishes; the app walks the release; the publish is off the request path | 17.12.1, 17.12.10; spike 27 | done (#270) |
| D3 | The Worker read API and the app's move to it: resources, `published_at`, ETags, cursor pagination, the caller's pending overlay | the app boots from the API; a `304` works; a pending edit is visible to its author; no bulk endpoint | 17.12.1 | merged (#272, 2026-12-16, commit 28dda4a4) |
| D4 | View images: one per page, `media/<sha>` upload, `/img/<sha>` on one origin, the immutable cache; the legibility gate | the view image passes the row check on the phone; a second view costs no Worker request; the 10 GB budget is measured | 17.12.4; spikes 28, 29 | merged (#273, 2026-12-16, commit 26170531); the manual phone legibility/row-check gate remains user verification |
| D5 | The outbox and the sync agent: `Idempotency-Key`, `If-Match`, `202` + the operation; ticks and rotation first, then review decisions, story, identity and document review; parked commands | an applied-twice command is a no-op; a stale command parks; a crash leaves no partial state; the outbox replays | 17.12.2, 17.12.7; spike 30; 18.12.15 | merged (#274, 2026-12-16, commit e1f6146d) |
| D6 | **Milestone F — the remote review.** Open claims, reopen, the pending state; the reviewer works while the laptop is off | a confirmation and a reopen round-trip; the release carries only the open claims; the laptop applies on return | 17.12.1; D42 | merged (#275, 2026-12-16, commit 2426df59) |
| D7 | Chat and identify through one shared TS engine (Worker remote; the same engine for LAN through the Node bridge); the D1 session log; the canonical transcript mirrors to SQLite | the LAN and remote review/identify flows run the same engine — the Python modules are facades only, no second engine; the PRD review cases pass on the shared engine; a retried message returns the existing row; the remote key stays in the Worker | spike 25 | in review (#276); LAN parity restored 2026-12-19; shared engine bridge restored 2026-12-20 |
| D8 | Remote re-read: the TS row-adjust module, the view image, the VLM, the `page.reread` outbox command; the result queues for the laptop | the corrected rows match `Rows.adjust`; the laptop re-validates and applies; no original is requested | 17.12.4; spike 28 | in review (#278) |
| D9 | Uploads and phone capture: R2 staging, the asset pull, re-hash, derivatives | a phone photo uploads, pulls, hashes, derives and appears; a staged object is deleted after the pull | 17.12.9; `MULTI-DOC-IMPORT-PRD.md` | todo |
| D10 | The app's offline shell, the pending/release-age UI and the remote cache | the app browses offline after one visit; the age and pending count are visible | 17.12.1 | todo |

### E — retire and re-layout

| ID | Increment | Acceptance | Gate | State |
|---|---|---|---|---|
| E1 | The rest of the `loft/` move (`records`, `document`, `pipeline`, `archive`, `app`) and the layer rules in `tests/test_architecture_layers.py` | `persistence` depends only on `domain`; `domain` depends on neither persistence nor surfaces; `sqlite3` only under `loft/live/` | 19.10.1 | in review (#279) |
| E2 | Delete the file write path, the work files and the old `publish`; update `Makefile`, `README.md`, `AGENTS.md` and the routing docs | no served path writes the tree; no doc points at a deleted command; no open `port` row for the retired home; `make test` | — | todo |
| E3 | **Milestone G — the final proofs.** Rebuild, restore, the 2060 walkthrough, the no-PII guard against both the DB and the export, the off-site copy, the 10k/50k measurements; retire the old-shape tree once they pass | every gate in `10-spikes.md` is green on the real archive; the fresh-copy walkthrough passes | all | todo |

### F — the product slices

The slice definitions and acceptance stay in `PLAN.md`; this table adds only
the sequencing.

| Slice | Lands after | Blocked by |
|---|---|---|
| 2 — phone capture & curation | D9 + D1 | uploads, remote auth |
| 3 — show mode | anywhere on the LAN; D2 for the remote | nothing in this plan — it needs only a projection |
| 4 — testimony at scale | text: B5; chat: D7; semantic search: C3 | voice is independent of this plan's storage work |
| 5 — trust & continuity | C4 + C5 | the nightly job and the withdrawal/rebuild gates |
| 6 — scale & polish | D2 + D4 + D10 + the 10k measurement | the release, the images and the cache |

## Risks and open questions

| Risk | Mitigation |
|---|---|
| The compatibility exporter must reproduce the exact file shapes the old readers parse (B1–B6) | Every flip diffs the exported file against the old file on a real sample; the app walk runs on the flipped surface; the exporter is a target component, not a throwaway |
| The import's field-by-field mapping (statuses, dates, versions) hides a loss until cutover | A3/A4 compare fields, not counts; A7 samples 10 items / 5 people / 5 documents; A8 compares the rebuilt tree |
| The worker depends on the service from B6 on | The service is supervised from A1 (`README.md` "Supervised dev server"); the daemon retries; a service-down pipeline is visible |
| The remote cannot start without accounts | D1 lists the prerequisites; no D work is scheduled before they exist |
| The 50k-page / 10k-item scale is assumed, not measured | A7/A8, C3 and D2 measure size, publish time and query time; C8's synthetic 50k measurement is recorded in `pipeline-db-measurements.md`; a failed measure changes the design, not the plan |
| The flip window interrupts use | A read-only freeze and a runbook; a rehearsal on a copy; the rollback is the old service on the frozen old-shape tree |
| The DDL may not cover every table, index and trigger in `05` §18.4 | A1 reconciles them before the store is written; the migration test pins the hash chain |
| The app's read shape is an implicit contract | B7 treats the published JSON as a contract and diffs it; D3 moves the app deliberately |
| The DB's home | The internal disk (`LOFT_DB_PATH`), never the big disk; the backup covers the big-disk content separately |

## Start here

Every step begins with its failing tests.

1. **A0** — move `loft` to `scripts/loft`; create the package. Small, mechanical,
   unblocks everything.
2. **A1** — schema, store, verify, the architecture rule.
3. **A2** — events, content, one change, one projection, the contract suite.
4. **A3** — the identity import on the big disk. The first increment that
   proves the schema against real data.

Do not start B until A7 and A8 pass on the real archive. Do not start Phase D
until its prerequisites exist.
