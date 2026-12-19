# AGENTS.md

Instructions for AI agents working in this repo. Humans can read this too.

## Quick start

- `make setup` — create venv, install Python + JS deps, install pre-commit hooks.
- `make test` — lint + typecheck gate, then the full suite (pytest + vitest).
- `make serve` — serve `app/` at http://localhost:8000.

## Testing Rules

- ALWAYS use `make` targets; NEVER construct ad-hoc test commands.
- CI runs the gate in `.github/workflows/ci.yml`: `make setup && make lint-github
  && make coverage && make verify`, then the no-PII guard, `make lucidlint` and
  `make evals` — the suites run ONCE, inside `make coverage`.
- `make test` and `make coverage` both depend on `make lint` and
  `make typecheck` — lint gates test.
- Three selections, never mixed: `make test` = the fast unit gate
  (excludes `eval` and `archive` markers via addopts; the Worker unit tests
  are in the vitest run); `make verify` = the archive-quality data checks
  (`-m archive`, skipped in CI — no archive); `make evals` = the real-model
  evals (`pytest -m eval` for memory/geometry plus the Worker review/identify
  evals under `worker/evals/` through vitest; need the API key; CI runs them
  only when `OPENAI_API_KEY` is configured). Split (user: `make test` must
  stay fast).
- Tests must be deterministic: no wall-clock, network, or order dependence
  (see `docs/testing-standards.md`).

## Where things live — decision tree

| Task | Route to |
|---|---|
| Adopt / ingest planning (the batch adoption flow's docs) | `docs/PLAN/INGEST-PLAN.md` |
| Product requirements, scope, personas | `docs/PRD/PRD.md` |
| Architecture, stack, data model, decisions | `docs/TECHSPEC.md` (the index; components in `docs/TECHSPEC/`) |
| The remote API — resource endpoints, pagination, idempotency, the outbox mapping | `docs/TECHSPEC/04-live-system.md` §17.5.1–17.6.2 |
| The remote Worker (Google OAuth, D1 accounts, internal account routes) and the laptop mirror | `worker/` (`worker/src/remote_app.ts`, `worker/wrangler.toml`); `schema/d1.sql`; `loft/app/api/account_mirror.py`; `docs/TECHSPEC/00-deployments.md` ("The remote backend app", "Authentication") |
| The remote read model (Snapshot, R2 release publisher, Worker release serving) | `loft/archive/export/snapshot.py`, `release_publisher.py`, `r2_store.py`; `worker/src/release_store.ts`; `loft publish-read-model`; `docs/TECHSPEC/00-deployments.md` §The read model |
| Pipeline stages, stage completion (the live row), and per-page recovery (`make pipeline ARGS="process\|review\|printed <batch>"`) | `docs/TECHSPEC/03-import-and-pipeline.md` §16.14.2 |
| Layout / geometry experiments ledger (the ink work's measured findings) | `docs/PLAN/geometry-experiments-log.md` |
| Serving the app — foreground `make serve`; the supervised hub spec that survives daemon restarts | `README.md` (Quick Start → "Supervised dev server") |
| The PLAN/ work logs (the UX loop, the linter, the geometry ledger) | `docs/PLAN/ux-fixes-plan.md`, `docs/PLAN/lucidlint-review-log.md`, `docs/PLAN/lucidlint-snag.md`, `docs/PLAN/geometry-experiments-log.md`, `docs/PLAN/INGEST-PLAN.md` |
| The layout stage's grouping and strip path (the grouping read, the strip route) | `docs/TECHSPEC/03-import-and-pipeline.md` §16.14.1, §16.17 |
| Acting on lucidlint findings (fix-engine workflow, baseline, per-file checks) | `skill://lucidlint-workflow`; the repo's findings log at `docs/PLAN/lucidlint-review-log.md` |
| The layout requirements (VR19–24) | `docs/TECHSPEC/03-import-and-pipeline.md` §16.17; `docs/PRD/TRANSCRIPTION-REVIEW-PRD.md` VR19 |
| The kinds of writing (body, interjection, marginalia, note) and the interjection's point | `docs/PRD/TRANSCRIPTION-REVIEW-PRD.md` ("The kinds of writing", "The interjection's point"); `docs/TECHSPEC/03-import-and-pipeline.md` §16.18 |
| The reader — how a page's writing is found and boxed, and its acceptance check | `docs/box-detection.md`; `loft/pipeline/detect/reader.py`, and the check `Rows.validate` in `loft/document/rows/rows.py` |
| The per-word detection internals (ink → connected marks, baseline/waistline measurement, the streak-rule drop) | `loft/document/detect/mark.py` (`find_marks`, `baseline_row`, `waistline_row`); the page ruler `loft/pipeline/detect/ruler.py`; pinned by `tests/pipeline/test_reader.py` |
| Showing the user a visual artifact (renders, maps, zooms, case sheets) | `.omp/skills/show-the-user/SKILL.md` — existing tooling only, LAN URL, self-check before presenting |
| The segment/box review & edit UX (user stories, the box-issue taxonomy, the corner rulings) | `docs/PLAN/segment-review-stories.md` |
| The row review's phone surface (the purpose, the two colour layers, the draw→redraw loop; PROPOSED) | `docs/PLAN/row-review-ux.md` |
| The page categories (photograph, writing printed/handwritten, postcard face, form, drawing) and what each implies for the read | `docs/PLAN/page-categories.md` |
| What a batch still needs, and the stage that completes it (the reconciler, the watch, the resync, `loft work --plan/--batch`) | `loft/pipeline/stage_table.py` (the stage order and each stage's gap check), `loft/pipeline/reconcile.py` (`Reconciler: plan + run`), `loft/pipeline/worker.py` (`Worker.watch`); `docs/TECHSPEC/03-import-and-pipeline.md` §16.14.2 |
| The derivative path layout — the oriented and view images | `loft/pipeline/artefacts.py` (`BatchArtefacts`); the guard test is `tests/test_architecture.py` |
| Which model is used where, and the Cloudflare AI Gateway endpoint | `loft/pipeline/model/config.py` (`CHAT_MODEL`, `BOUNDARY_MODEL`) |
| How a drawn row line corrects a page (replace a covered row; claim only the words the line runs along; leave the rest) | `docs/PLAN/row-correction-rule.md`; `loft/document/rows/rows.py` (`_Claims`) |
|Interview/observation instruments|`docs/DISCOVERY.md`, private session records|
| The story-capture flow spec ("Add your memory") | `docs/PRD/MEMORIES.md` |
| The artifact-import flow spec + its rules (A–S) | `docs/PRD/IMPORT-PRD.md` — the ingest-side planning spec: `docs/PRD/INGEST-PRD.md` |
| The transcription-review surface spec | `docs/PRD/TRANSCRIPTION-REVIEW-PRD.md` |
| Sign in and verify the rendered review surface (boxes on text) | `docs/review-surface.md` |
| The archive durability rules + the research corpus | `docs/archive-durability.md`; `research/archive-longevity-research.md`, `research/ocr-correction-ux-tools-guide.md` |
| The multi-document capture seam (batches, hashes, sidecars, labels) | `docs/PRD/MULTI-DOC-IMPORT-PRD.md` |
| UI / visual conventions (the pattern library) | `docs/UI.md` |
| Chat / capture-dialog conventions | `docs/CHAT-UX.md` |
|UX loop working log (statuses, open items)|`docs/PLAN/ux-fixes-plan.md`|
|Design decisions with rationale (the register)|`docs/PLAN/design-decisions.md`|
| Precedent research | `docs/PRECEDENT.md` |
| The object model — the classes and the document chain | `docs/object-model.md` |
| Project plan, slices, urgency | `docs/PLAN/PLAN.md` |
| The work remaining on the current subset (pipeline, ingest review, layout seams) | `docs/PLAN/WORK-PLAN.md` — the detailed designs are linked per item |
| The DB rewrite's order, phases and per-increment gates | `docs/PLAN/REWRITE-PLAN.md` |
| Recovering orphan review batches into the registry and live DB (`loft repair-review --marker … [--dry-run]`) | `loft/archive/repair_review.py`; `docs/PLAN/remote-remediation-plan.md` |
| Remote review remediation — one review implementation, old-site test parity and CI-only deployment | `docs/PLAN/remote-remediation-plan.md` |
| The B7 flip (the read flag, the walk, the freeze, the rollback) | `scripts/cutover.sh`; `loft/cli/cutover.py`; `docs/PLAN/rewrite-flip-runbook.md` |
| The plans folder's map (plan vs record) | `docs/PLAN/README.md` |
| The whole-repo review's findings and their fixes (a record) | `docs/PLAN/review-backlog.md` |
| Code conventions | `docs/coding-standards.md` |
| Code organisation, layers and the persistence boundary (`LiveStore`, `Change`, repositories, the per-table gateways in `loft/live/tables/`, import rules) | `docs/TECHSPEC/08-code-organisation.md` §19 |
| The one-time migration from the file archive to the database | `docs/TECHSPEC/11-migration.md` |
| The nightly export/backup/retention run, the systemd timer and the restore drill | `docs/TECHSPEC/07-exports.md` §17.9; `loft/archive/operational/nightly_job.py`; `make install` (the script is `scripts/install-nightly.sh`); `deploy/systemd/` |
| Cutting a release (semver tag, CI gate, generated notes, checksummed archive, build provenance) | `.github/workflows/release.yml`, `.github/release.yml`; `README.md` ("Releases") |
| Deploying remote code (single-click CI gate, one built artifact, Pages/Worker, smoke; no local bypass) | `.github/workflows/deploy-remote.yml`; `scripts/deploy-app.sh`, `scripts/stage-app.sh`; `docs/TECHSPEC/00-deployments.md` |
| Undoing a bad change — the compensation event, the withdrawal marker, `loft withdraw` | `docs/TECHSPEC/05-schema.md` §18.7; `loft/live/withdrawal/`; `tests/live/test_withdrawal.py` |
| The human archive — the dated document tree, the scan image leg, the sha/phash re-find | `docs/TECHSPEC/07-exports.md` §18.8; `docs/object-model.md` (the model summary) |
| Test conventions | `docs/testing-standards.md` |
| A real-model eval went red, or a condition is flaky | `docs/testing-standards.md` § "When a real-model eval fails" — the prompt is the fix; never re-run, sample around, or weaken the gate |
| Documentation conventions | `docs/writing-documentation.md` |
| Writing or editing a prompt (the review, memory, transcription instructions) | `skill://prompt-craft`; the form rules are `docs/writing-documentation.md` |
| Documentation structure — the required doc set, folder rules, discoverability | `docs/documentation-structure.md` |
| UX standards (the reviewer rules and UX-process norms) | `docs/ux-standards.md` |
| UX spec — the PRD's UX answers + the journeys to usability-test | `docs/UX.md` |
| Real content (people, relationships, items, story text) | the live DB; the export is `archive/` (the dated document tree + the scan image leg); the repo is data-free. `./scripts/loft publish` regenerates `app/data` for local serve |
| Where an artefact lives (the archive's legs: identities, items, sessions) | `docs/TECHSPEC/07-exports.md` |
| Fictional content for examples and fake instances | `loft/archive/fiction.py` — the Barlow family (Aria, Jack, Meg, Harry, Nora, Lily, Pip; Mrs Rosa Quinn) and Mallowfield/Riverfield; never real names |

Read the relevant doc before changing behavior. **Before any code change, read `docs/coding-standards.md` — it is the standing contract for how code is written here, not a reference to consult when in doubt.** **Before any documentation change, read `docs/writing-documentation.md`.** **Before writing or editing any prompt, read `skill://prompt-craft`** — a prompt is an instruction an agent acts on, and the prompt modules carry no history lessons (`docs/writing-documentation.md` § "No history lessons"). The PRD's §10 principles are
product law: the app arranges evidence, never interprets it; no censorship by
default. Real content never lives in code (`docs/coding-standards.md`).

## Tool selection

- Python tools: `tools/` — ruff (lint/format), pyrefly (types), pytest.
- Web app: `app/` — vanilla ES modules. NO framework, NO runtime npm deps; a
  dev-only esbuild step (`make app-build`) packs the boot graph into
  `app/dist/` and leaves each view a lazy chunk (D49). The server's reloader
  watches the backend only: after editing `app/` source, run `make app-build`
  (or restart `make serve`). eslint + prettier + vitest are dev-only tooling.
- Everything goes through `make`; npm/pytest/ruff are invoked only inside
  make targets.

## Git workflow

- NEVER commit to main. Branch off main, PR required, protected main.
- Auto-merge is armed by `.github/workflows/pr-automerge.yml` (the
  omp-config reusable workflow, App token) on every PR and re-armed on every
  review — never run `gh pr merge --auto` by hand. The human approval and the
  required checks still gate the merge.
- NEVER commit with `--no-verify`. If a pre-commit hook blocks a commit (a
  formatter modified files), re-stage the modified files, verify the staged
  diff matches your intent, and re-commit with the hook.
- Atomic commits; reference issues with `Fixes #N`.
- **Never report a state change from a piped command**: `git commit -q -m
  "<subject>"`, then read `git log -1 --format=%s` back. `scripts/commit.sh
  "<subject>"` formats, commits and does the read-back; the rule is
  `skill://pr-workflow` § 1c.
- Archive data is NEVER committed: the `archive/` directory is gitignored
  and data-free in the repo; the real family content lives on the
  workspace volume and is regularly backed up. The archive's durability
  rules: `docs/archive-durability.md`.

## Public repo (user)

- The live repo is **the-loft** (github.com/ashbywinch/the-loft); local
  `main` tracks `origin/main`. The private repo (family-history-album) is
  **frozen** — it keeps its full history but receives nothing; no local
  remote points at it.
- Pushing is a normal `git push`: main is protected (the `build-and-test`
  check is required, force-pushes and deletions are disabled), so a push
  runs the full gate — including the no-PII guard — before CI goes green.
  No rebuild, no force-push, no release step: the public history is clean
  (it starts at the scrubbed root), so ordinary commits accumulate on it.

## Secrets

- Real secrets live in the shell environment — never in code, docs, logs, or
  `.env.example` (values there are blank by definition).
- In shell: `test -n "$VAR"` to check a variable — NEVER `echo $VAR` (leaks).
