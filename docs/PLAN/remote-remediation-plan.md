# Remote review remediation plan

**Status:** proposed. No review behavior is fixed until its acceptance test is
red on `main`, then green through this plan.
**Scope:** the whole user-visible review surface — LAN and remote — plus its
read model, migration/repair path, test corpus and deployment path. One
implementation, one oracle, one deployment route.
**Purpose:** restore exact old-site review behavior, keep it identical across
LAN and remote, port every old-site test scenario, and make remote code
deployment a protected CI action that cannot be bypassed.

## Progress

- **Identify review (landed).** LAN `/api/identify/document/{item_id}` is
  restored over the current Archive/live-store seams with Python facades under
  `loft/pipeline/identify/` over the shared TS engine (through the Node
  bridge, with the shared `worker/src/identify/identifier_prompt.json` and
  the same scenarios as the Worker engine); `/api/identify/decide` keeps its four determinations, and
  the remote `identity.decide` outbox command accepts `estimated` with the
  family's words. The Worker serves `GET /api/items/{item_id}/identification`
  as the release + caller-pending-overlay view of the document's item refs,
  referenced records, claims and pending count; `POST
  /api/items/{item_id}/identify-requests` is read-once and the app's identify
  page uses the Worker resource/ref routes when `state.remote`, never the LAN
  `/api/identify/...` routes. Old server scenarios are ported in
  `tests/pipeline/test_server.py`; remote/API/app coverage is in
  `worker/tests/review_chat.test.ts` and
  `app/tests/views/identify.test.js`.
- **Import-review flow (landed).** LAN `/api/review/text` is restored with
  Python facades under `loft/pipeline/review/` over the shared TS engine
  (through the Node bridge, with the Worker review prompt JSON and the old
  server scenarios in `tests/pipeline/test_server.py`). The Worker serves `POST
  /api/review-sessions/{session_id}/start`, records app lines and runs the
  review chat through `POST /api/review-sessions/{session_id}/messages`, queues
  `review.decide` through `POST /api/review-sessions/{session_id}/decisions`,
  and serves `GET /api/imports` (and `/api/imports/{id}`), `/api/people` with
  the caller's pending proposals and decisions overlaid. The laptop's
  `review.decide` outbox command applies the person resolution and session
  decision in one change (`tests/live/test_command_apply.py`). The app's
  import view uses the Worker session routes when `state.remote` and loads
  overlaid imports at boot, never the LAN `/api/review/...` routes. Coverage:
  `worker/tests/review_chat.test.ts` and `app/tests/views/import.test.js`.
- **Restored Python unit suites.** The old review/identify unit suites deleted
  in `6f925e1e` are restored and ported to the `loft.pipeline.identify` and
  `loft.pipeline.review` facades over the shared TS engine: `tests/pipeline/test_identify.py`,
  `tests/pipeline/test_surfacing.py`, `tests/pipeline/test_document_claims.py`,
  `tests/pipeline/test_review.py` and `tests/test_prompt_text.py`. The
  eval-condition suites were already ported to the Worker
  (`worker/tests/review_engine.test.ts`, `review_eval.test.ts`).
- **Shared review/identify text.** Every prompt, user-turn template, fact and
  knowledge rendering, loop message, tool answer, error/warning text,
  conversation label and receipt template now lives once in
  `worker/src/review/prompt_text.json` and
  `worker/src/identify/identifier_prompt.json`, read by the shared engine and
  exposed through the bridge; `tests/test_prompt_text.py` and
  `worker/tests/prompt_text.test.ts` pin the loader, every field and the
  bridge's prompt view. The review, search, tool harness, claim, surfacing and
  identification logic live once in the Worker's TypeScript modules; Python
  keeps only wire records and facades.
- **Next increment — rendered/deployed verification and the P3 scenario
  manifest.** Exercise the identify and import-review flows in the rendered
  remote smoke (after a CI-only deploy) and close the remaining machine-checked
  scenario mapping for the old review/identify suites.

## Invariants

- **Old site is the oracle.** Every old-site review behavior and scenario test
  has a ported test in the new codebase or a named covering test. No old test
  is deleted until its replacement is green.
- **One readiness rule.** `loft/live/review_readiness.py` owns page status and
  `is_ready`. No Python, JavaScript or TypeScript file re-spells the ready
  statuses or treats a missing status as ready.
- **One batch review projection.** `loft/live/review_batches.py` owns batch
  pages, boundaries, documents, row checks and readiness. LAN routes, release
  snapshots, parity checks and tests consume it. The Worker serves the
  published release and pending-command overlays; it does not derive review
  policy.
- **One hub renderer.** LAN and remote pass the same normalized review-hub
  model to one renderer. Transport adapters differ; section order, cards,
  counts, labels, empty states and navigation do not. One DOM-equality test
  pins it.
- **No hand patching.** Live DB, registry, work tree, claims and release files
  change only through migration, repair commands or versioned service
  commands, after a verified backup. Each repair ends with parity, store gates,
  rebuild equality and release checks green.
- **CI owns code deployment, with one owner break-glass path.** Pages and
  Worker normally deploy only from the protected deployment workflow.
  Long-lived deployment credentials are absent from the laptop; local deploy
  scripts refuse unless called by CI. The sole manual path is an explicit,
  documented owner-only break-glass override requiring credentials supplied
  manually at invocation time (never stored on the laptop, in `.env`, or in
  the repo), and it is logged. It is not an agent route and does not replace
  the workflow. R2 read-model publication remains a separate laptop operation
  with its own parity, schema and rollback gates (accepted: CI has no laptop
  DB).

## Canonical review-hub model

The hub model is the same object for LAN and remote rendering:

| Field | Contents |
|---|---|
| `batches` | one entry per batch with `batch_id`, `label`, `status`, `pages`, `boundaries`, `pages_pending`, `documents_ready`, `documents_partial`, and all document summaries with pages and status |
| `claims` | open claims and counts by origin (`import`, `document`, `memory`, `integrity`) |
| `imports` | pending import-review sessions with title and waiting-person summary |
| `identify` | catalogued documents with proposed people/places and whether identification has run |
| `drafts` | unfinished stories visible to the reviewer, with the reviewer's own drafts separated |
| `pending` | the caller's pending outbox commands for documents and pages |

Section rules are the old site's: **Check the rows** lists batches with
`pages_pending`; **Transcriptions** lists open batches with ready or partial
documents, one card per batch with progress text; **Before the row check**
lists open batches with boundaries and no ready page; import sessions,
identify and drafts follow. A batch card opens the batch view; a row-check card
opens the first waiting page; all link targets match the old site.

The document and page payloads carry derived `status`, `pages_ready`,
`ready`, rows, reading, correction, ticks, links and image URL. Derived
booleans come from the shared readiness helpers; adapters never infer them
from missing fields.

## Data sources by surface

| Surface | Source |
|---|---|
| LAN hub and drafts | live store through `ReviewView` and the shared review projection |
| R2 release `review/index.json` | the same shared projection plus claims, import sessions, identify and draft summaries |
| R2 release `review/<document_id>.json` | document, pages, derived page states, rows, boxes, correction, ticks, links |
| R2 release `batches.json` | browse batch metadata; review batches come from `review/index.json` |
| Worker `/api/review` | release hub model with the caller's pending-command overlay |
| Worker `/api/documents/{id}` and `/api/pages/{id}` | release document/page plus caller's pending overlay |
| Remote writes | Worker resource routes for rotation, row texts, correction, ticks, reread, document review, identity, story, chat and identify; no `/api/sync` calls off-LAN |

## Phases and gates

| Phase | Outputs | Gate |
|---|---|---|
| P0 — Red contract | Named failing tests for every reported defect and the golden review fixtures they use | Each new test fails on current `main` for the expected behavior; existing tests are recorded as locks, not presented as new red tests |
| P1 — Migration repair | A deterministic importer/repair command and release builder that reproduce old-site review state from the file oracle and repair the live store | Fresh migration and live repair match the golden fixture; store gates and rebuild equality pass; no batch/work folder/page status difference is unreported |
| P2 — One implementation | Shared readiness, batch projection, hub model and one hub renderer; remote adapters for hub, batch, document, row screen, corrections, ticks, reread, imports, identify and drafts | Local and remote DOM equal for every fixture; no duplicated readiness/status literals or renderer; no `/api/sync` or `/api/auth` fallback on remote routes |
| P3 — Complete test parity | Machine-checked scenario manifest mapping every old test to its new home; all mapped tests green; browser/deploy tests | No unmapped old scenario; no deleted old suite without a green covering test; red-green evidence for every fixed behavior |
| P4 — CI-only deploy | Protected single-button CI deploy workflow, one-build artifact, authenticated rendered smoke, credential lockdown, R2 publish gates and rollback | Workflow dispatch on `main` deploys and passes rendered smoke; local/manual deploy paths are refused; failed smoke cannot leave a new code or release live |
| P5 — Reconciliation | Updated TECHSPEC/PLAN/AGENTS/runbooks/test ledger; old duplicated paths deleted; statuses match reality | All gates above green and docs contain no claim contradicted by code |

### P0 — Red tests and fixtures

Add and run these red tests before implementation changes:

| Test home | Required scenario | Expected current failure |
|---|---|---|
| `app/tests/views/remote_review.test.js` | remote hub DOM equals local hub DOM for the same batches (`rows`, ready/partial transcription batch, before-row-check batch) | remote renders per-document cards and misses local sections |
| `app/tests/views/remote_review.test.js` | one transcription card per batch, with progress, never one card per open document; before-row-check card opens the batch with waiting documents | flat 24-document pile remains |
| `app/tests/views/remote_review.test.js` | remote hub renders import sessions, identify and drafts exactly as local hub, including empty and unauthorized states | remote source lacks those sections/data |
| `app/tests/remote_review.test.js` | remote document/page adapter derives `pages_ready`, `ready` and page statuses identically to local drafts (rows pending, direct, partial, corrected, strip layout) | missing status treated as ready; statuses hardcoded |
| `app/tests/views/rows.test.js` | remote row screen loads from `/api/pages/...` and queues remote correction/tick/reread routes without `/api/sync` | rows screen has no remote path |
| `tests/live/test_remote_review.py` | release hub/index carries every section and document/page state the local hub computes | release review payload omits work |
| `tests/live/test_review_readiness.py` | rows pending, direct ready, layout/oriented and before-gate transitions follow the old-site rule | definitions drift or missing cases |
| Worker `review_api`/`read_api` tests | `/api/review`, `/api/documents`, `/api/pages` are pure release + overlay projections and match the released hub model | Worker shape/overlay differs |

Existing tests that already lock landed behavior stay green: they are
regressions, not the red P0 evidence. P0 is complete only when the new tests
are confirmed failing and their failure output is recorded in the PR.

Fixtures are committed fictional data (`Barlow` family/Mallowfield/Riverfield)
covering: rows pending; direct printed/structured read; partly checked
document; corrected page; confirmed and rejected documents; before-row-check
batch; pending import session; unfinished story; proposed identify refs;
pending outbox overlays; empty, error and 401 states. Real archive checks stay
in the archive-marked acceptance tests.

### P1 — Migration and repair

1. **Inventory.** Compare every registry batch, every work folder, every scan
   folder, every page, document, claim and open queue item. Report work folders
   with no registry/DB row and registry/DB states with no file equivalent; none
   may be silently ignored.
2. **Fix importer and reconciler.** Produce page/document/claim/readiness state
   matching the old-site oracle, including direct reads, strip-layout pages,
   unverified rows and before-row-check batches.
3. **Repair live store** through the same importer/repair command after a
   verified backup; never edit SQL, registry JSON or R2 objects by hand.
4. **Two explicit parity gates:**
   - **Migration parity (file oracle → DB):** before retirement, compare
     normalized review facts from the frozen file registry/work tree with the
     DB-derived hub model, document readiness, claims and release snapshot.
     Raw wire shapes are compared through wire-contract tests, not raw JSON
     equality.
   - **Runtime parity (DB → release):** after the DB is authoritative, compare
     the DB hub model with the published release's normalized review facts,
     document/page states and claim origins. It must not require the retired
     file tree.
5. **Acceptance:** fresh migration fixture and live repair both match golden
   normal forms; `loft verify --gates`, event chain, rebuild equality,
   migration parity and runtime parity are green; no unregistered work folder
   or lost row-check batch remains.

### P2 — One implementation

- Backend: move the batch/document/hub projection into one module set under
  `loft/live/` using the readiness helper. `ReviewView`, `Snapshot`,
  `parity.py`, tests and release schema consume it. Remove status tuples and
  duplicated document/readiness loops from `review_view.py`, `snapshot.py`
  and `parity.py`.
- Frontend: one normalized hub renderer consumes the canonical hub model.
  Local and remote adapters only fetch/translate their transport and pending
  overlays; delete the separate local/remote section predicates and markup.
  The remote document/page adapters use the shared readiness values from the
  release, never status literals or missing-status defaults.
- Remote surface: port the complete old-site review flow to Worker routes:
  hub, batch view, document view (including before-row-check waiting docs),
  row screen with corrections/ticks/rotation/reread, import chat, identify and
  drafts. No remote code calls `/api/sync` or assumes a LAN server.
- Worker: `/api/review`, `/api/documents/{id}`, `/api/pages/{id}` and the
  pending overlay are pure projections of release files + D1 commands. Review
  policy changes only in the Python shared projection and release schema.
- Architecture checks: add tests that fail if ready status literals appear
  outside `review_readiness.py`/generated contract, if a second hub renderer
  or section builder exists, if remote adapters call LAN `/api/sync`, or if a
  release/API derives readiness independently.

### P3 — Complete test port and parity

- **Old-site corpus.** Freeze the old-site test inventory from the tree before
  the rewrite/port deletions: the Python review/identify suites at parent
  commit `69c4ef2431a26c17adaeec6c4713cef8f83ffc54` (deleted in `6f925e1e`),
  plus the old file-server route/drafts tests (`tests/pipeline/test_server.py`
  and its old fallback cases), app review/rows tests, Worker tests and walk
  tests. Record the exact source paths and commits in the manifest.
- **Scenario manifest.** Add a committed machine-checked manifest with one row
  per old test scenario: source suite, old test id, disposition (`port` or
  `replace`), new test id, and reason when replaced. Extend
  `tests/test_port_ledger.py` (or its successor) to fail on an unmapped old
  scenario, a missing covering test, or an open disposition.
- **Port first.** Restore old review behavior in tests before deleting any old
  test path. Deleted old suites already vanished in `6f925e1e` must have
  explicit covering rows in the manifest; missing scenarios are added now.
- **Required additions:**
  - local-vs-remote rendered hub, batch, document and row-screen equality;
  - rows-pending / before-row-check / partial-ready / direct-read fixtures and
    real-archive acceptance;
  - Worker R2 release selection, ETag/pending overlay and review/pages APIs;
  - outbox apply paths for every remote write;
  - migration/repair determinism and rebuild equality;
  - deployment workflow structure, artifact digest, smoke auth and refusal of
    non-CI deploy.
- **Gate:** `make test`, archive checks, `make verify`, evals where red, and
  the deployment smoke pass together. A green unit suite without the rendered
  and deployed checks is not acceptance.

### P4 — Single-click CI deployment

- **Separate workflow.** Add `.github/workflows/deploy-remote.yml` with
  `workflow_dispatch` (single button on `main`) and `workflow_call` from the
  tag release workflow. Manual dispatch runs only checks + remote code deploy;
  it never creates a GitHub Release. Release tags call the same reusable
  workflow before publishing assets.
- **Verify the tested commit, then deploy its artifact.** A commit reaches
  `main` only through the required `build-and-test` gate, so deployment/release
  must not rerun the test suite. CI stages and uploads the Pages artifact under
  the tested commit's SHA. A `verify` job checks that the exact SHA is on
  `main`, has a completed successful `build-and-test` check run, and has the
  successful CI run carrying both artifacts; deploy jobs download the staged
  Pages app and the `wrangler deploy --dry-run --outdir` Worker bundle by run
  id and deploy them (the Worker with `--no-bundle`). No deploy step rebuilds
  or retests either app.
- **Deploy.** `deploy-pages` and `deploy-worker` run in a protected GitHub
  environment on a `main` commit, with concurrency locked, least-privilege
  Cloudflare tokens only in that environment. `scripts/deploy-app.sh` is used
  by CI from the staged artifact, not a second copy of staging logic.
  Long-lived local `.env` loses Pages/Worker deploy credentials. An owner-only
  break-glass path remains: local scripts refuse unless `GITHUB_ACTIONS=true`
  or an explicit break-glass flag is set together with manually supplied
  deployment credentials; the override is documented, never stored as a
  reference, and logged with the operator and commit. The break-glass path
  runs the same local gate and single-build staging before deploying, and
  records the result; it exists only for CI outages. Normal use and agent
  automation always go through the protected workflow.
- **Smoke after deploy.** Add a dedicated smoke auth path: Worker internal
  route minting a short-lived session for an active smoke account, gated by a
  separate smoke token stored only in the Worker and protected GitHub
  environment. A pinned Playwright job sets the session cookie, opens the
  deployed origin, asserts `/` boot asset digest, `/api/login`, `/api/release`,
  `/api/review` hub sections/counts and one document/page view, and checks
  unauthorized `/api/review` is 401. It logs only structural assertions and
  never family content or screenshots. Smoke failure marks deployment
  failed; Pages/Worker version retention keeps the previous version available.
- **Release ordering and rollback.** Code deploy verifies Worker/Pages
  compatibility with the current release schema before switching production.
  Pages/Worker deployment uses preview/versioned upload then promotion; on
  smoke failure it leaves or restores the prior production version.
- **R2 publication is data, not code deploy.** `loft publish-read-model`
  first validates schema, parity with the DB hub model, manifest hashes and
  content shas; it uploads the candidate release without a manifest, verifies
  uploaded bytes, writes the manifest last, runs the authenticated remote
  release/DOM verifier, and only then trims the previous release. If remote
  verification fails, it deletes the candidate manifest/files and keeps the
  previous release served. CI cannot access the laptop DB; runtime parity and
  release verification enforce this boundary. The user accepted this split:
  code deploy is the CI button; DB-backed R2 publication stays a gated laptop
  operation.
- **Workflow guard.** Add a CI check that validates workflow YAML, requires
  gate before deploy, requires smoke, forbids production deploy commands
  outside the deploy workflow/scripts, and asserts `workflow_dispatch` cannot
  publish a GitHub Release or deploy a non-`main` ref. A break-glass invocation
  is not a production deploy command path: it must require the explicit flag,
  manually supplied credentials and record the operator/commit.

### P5 — Reconciliation

Update in the same change that lands each phase:
`docs/TECHSPEC/00-deployments.md`, `docs/TECHSPEC/04-live-system.md`,
`docs/review-surface.md`, `docs/testing-standards.md`,
`docs/PLAN/REWRITE-PLAN.md`, `docs/PLAN/test-port-ledger.md`,
`docs/PLAN/rewrite-flip-runbook.md`, `AGENTS.md` and this plan.
Delete old duplicated review routes, renderers, test paths and stale status
claims only after their replacement rows are green.

## Acceptance matrix

| Behavior | Unit/integration | Rendered/browser | Deployed smoke |
|---|---|---|---|
| Hub sections, order, cards, counts, labels | shared projection + local/remote adapter tests | local and remote DOM equality | authenticated remote DOM |
| Rows pending / before row check / ready / partial | readiness and batch projection tests | row screen and hub cards | remote rows route present |
| Document, box and row review | Worker/Python command tests | rendered boxes, ticks, correction | page resource + pending overlay |
| Import chat, identify, drafts | session/claim/outbox tests | hub sections + item routes | remote API availability |
| Migration and live repair | fixture + archive acceptance | local hub golden | release matches DB parity |
| Deployment | workflow/static checks | local build artifact | one-click CI deploy + rollback |

## Start here

1. Run and record the P0 red tests; keep existing green locks labeled.
2. Fix the oracle and data repair path in P1; prove migration parity and runtime
   parity separately.
3. Collapse readiness, projection and rendering in P2; add architecture checks.
4. Close the old-scenario manifest and browser/deploy tests in P3.
5. Enable the protected deploy workflow, remove long-lived local deploy
   credentials, implement and document the owner break-glass guard, and verify
   rollback/R2 gates in P4.
6. Reconcile docs and delete old paths in P5.
