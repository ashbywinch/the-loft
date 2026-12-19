# The Loft

A family history museum on a tablet — a lens over a folder of family artifacts:
letters, photographs, documents, heirlooms. Vanilla HTML/CSS/JS web app with
Python tools; no framework, no runtime backend; a dev-only esbuild boot bundle
(`docs/TECHSPEC.md`).

**Status:** product docs complete (PRD v0.11), architecture reviewed, repo
scaffolded, **prototype shipped**, and the **letter-import experiment
landed** — the real 1949–2001 correspondence, the family record, the cast
and places imported through the process designed by interviewing the user
while trying it (see `docs/PRD/IMPORT-PRD.md`).
Serve it with `make serve`.

## Quick Start

```sh
make setup    # create venv, install deps (Python + JS), install pre-commit hooks
make serve    # build the boot bundle, then serve app/ on the LAN — the printed address works on any device (phone included)
make app-build # rebuild after editing app/ source — the server reload watches the backend only
make test     # lint + typecheck gate, then pytest + vitest
make coverage # tests with coverage report
```

From the database rewrite's B1/B2 the identity and item surfaces write through
the live database when one exists (`loft serve --db`, default `LOFT_DB_PATH` /
`~/.local/share/the-loft/loft.db`): a review decision, a save, a tombstone and
a document agreement are one change each, and the compatibility exporter
rewrites `people.json`/`places.json`/`orgs.json`/`themes.json`, the versioned
`assets/<id>/` sidecar/content chain and the review `imports.json` so the old
readers see the same tree. Without a database the server prints that writes stay on the file path
(the rollback).

The B7 read flip (the server reads and publishes from the live database) is one
command on the laptop: stop the server and worker, then run
`./scripts/cutover.sh`. It verifies the schema and gates, rebuilds the live
projections, proves parity, writes and verifies the nightly backup, publishes
`app/data` from the database, sets `LOFT_READ_DB=1` in `.env`, and freezes the
old-shape archive tree read-only. The remaining restart and walk are in
`docs/PLAN/rewrite-flip-runbook.md`.

CI runs the gate defined in `.github/workflows/ci.yml` (setup, lint-github,
coverage, verify, the no-PII guard, lucidlint and the evals) — the suites run
once, inside `make coverage`; never ad-hoc tool commands (see `AGENTS.md`).

### Releases

Releases are tag-driven. Bump `version` in `pyproject.toml` and `package.json`
together, merge to `main`, then push an annotated tag `v<version>` (for
example `git tag -a v0.1.0 -m "The Loft v0.1.0" && git push origin v0.1.0`).
`.github/workflows/release.yml` runs the same CI gate, verifies the tag is on
`main` and matches both version files, builds a checksummed source archive
with build provenance, and publishes a GitHub Release with generated notes
(`.github/release.yml`).

Remote code deployment is the protected **Deploy remote**
(`.github/workflows/deploy-remote.yml`) workflow: dispatch it on `main` for
the single-click gate → build-once → Pages/Worker deploy → smoke path; tags
call the same workflow. `scripts/deploy-app.sh` refuses local runs unless the
owner supplies the documented break-glass environment and credentials;
ordinary deployment is CI-only; pinned Wrangler is provisioned by
`make install-wrangler` into `.tools/wrangler`, and deploy scripts only ship
CI-tested artifacts. The read model's data publish stays the
separate `publish-read-model` laptop operation; it verifies uploaded bytes and
the Worker's live release before trimming the previous release, and discards
the candidate on failure.

### Supervised dev server (survives daemon restarts)

`make serve` in a terminal is the normal foreground dev server (Ctrl-C
stops it; nothing to configure). For a phone-facing server that must
survive daemon restarts and omp exits, start it through the hub with:

- **name:** `loft-dev` · **application:** `make` · **args:** `serve` · **cwd:**
  repo root
- **detached:** `true` (survives broker/daemon restarts — `persist`
  alone does not)
- **ready:** log banner `Uvicorn running` **and** TCP port 8000

The general rule lives in `skill://lan-server`; this is this project's
launch spec.

### The worker (scan pickup, UR3)

`./scripts/loft work` is one sweep: every pile in the scan area is registered
(adoption hashes it where it sits and never modifies it) and every batch is
reconciled — the engine stages whose artefacts are missing are run, and no
finished stage is ever re-run, so the sweep ends where a person takes over:
each read page waits on its row check. The queue is the artefacts plus the
registry's records.

`./scripts/loft work --watch 600` is the long-running mode: a change under the scan
area, the registry or the work tree is mapped to its batch and that batch is
reconciled then; a quiet interval is a full resync, the safety net for a
missed event or a lost marker. `./scripts/loft work --plan` prints each batch's
missing stages (and the reason for each) without running anything;
`./scripts/loft work --batch <batch-id>` reconciles one batch. A pass that dies half-way puts its
batch back to `pending`. A pass that is killed outright — its record left
`importing` — is put back by the next sweep: on this host the pass's own pid
decides (a dead pid is a dead pass, however recent the stamp), and a pass
stamped on another machine is judged by a six-hour grace. A record with no
stamp at all predates the stamping. The failure is printed with the batch's
id.
A batch a person has finished with, or one left `review` by a tool before the
rows stage existed, re-enters the queue explicitly:
`./scripts/loft work --requeue <batch-id>` (which requeues, then sweeps). `review`
itself is never touched automatically — it may be someone's work in progress.

For a worker that survives daemon restarts, the launch spec (same rule as
the server above): **name:** `loft-worker` · **application:** `./scripts/loft` ·
**args:** `work --watch 600` · **cwd:** repo root · **detached:** `true` ·
**ready:** the banner `worker: watching` (the watch reconciles on changes; 600 s is the resync interval).

### Nightly export and backup

`./scripts/loft nightly` writes the human archive and the operational backup,
verifies both, retains one nightly and two monthly snapshots with distinct
content, and marks the export verified in `sync_state`. An unchanged archive
writes no file and creates no new backup. `./scripts/loft drill` restores the
newest and oldest retained backup and checks each against its own manifest.

Install the user-level systemd timer with `make install`; it
runs at 02:00 local and `Persistent=true` catches up a missed run on the next
boot/login. `loginctl enable-linger "$USER"` lets it run while you are logged
out. The procedure is in `docs/TECHSPEC/07-exports.md` §17.9.

## Documents

| Doc | What it is |
|---|---|
| `docs/PRD/PRD.md` | Product requirements — the "why" and the "what" (v0.11) |
| `docs/PLAN/PLAN.md` | Project plan — thin slices, time to value |
| `docs/TECHSPEC.md` | Architecture — the index; the components are in `docs/TECHSPEC/` |
| `docs/PRD/MEMORIES.md` | Story-capture flow spec — "Add your memory" |
| `docs/PRD/IMPORT-PRD.md` | Artifact-import flow spec — the letter-import rules (A–S) |
| (private) worked-example review | Real-import lessons from the first letter |
| `docs/UI.md` | UI pattern library — tokens and components |
| `docs/CHAT-UX.md` | Chat / capture-dialog conventions |
| `docs/PLAN/ux-fixes-plan.md` | UX loop working log — findings and statuses |
| (private) interview records | Story-harvest and import-interview session records — not shipped |
| `docs/DISCOVERY.md` | Discovery instruments D1–D10 |
| `docs/PRECEDENT.md` | Precedent scan — what exists and what to avoid |
| `docs/coding-standards.md` | Code conventions |
| `docs/testing-standards.md` | Test conventions |
| `docs/writing-documentation.md` | Documentation conventions |

## Layout

- `app/` — the web app (vanilla ES modules; screens land with the prototype)
- `loft/document/` — the document model (the records and their typed loaders);
- `loft/pipeline/` — the ingest chain, its detect/rows/transcribe/model/api stage groups, and its evals;
- `tools/` — small command-line utilities: the archive object model (`archive`, `store`, `records`,
  `derive`), the publish pipeline (`publish`), the story assessor
  (`elicitation`), the import scripts (`import_*`), GEDCOM export/import
  (`export_gedcom`, `import_gedcom`), the LAN dev server (`serve`),
  `fake_data` (demo, fictional only)
- `tests/` — Python tests · `app/tests/` — JS tests (vitest)
- `archive/` — gitignored and absent from the checkout: the append-only store
  (items, identity tables, transcripts, scans) lives on the workspace volume
- The private interview records and worked-example review stay out of the public tree (real family content)
- `docs/` — the specs and standards (routing table above)

The archive (scans, sidecars, JSON) never enters the repository — `archive/`
is gitignored and data-free in the checkout; the real content lives on the
workspace volume and is regularly backed up (`docs/archive-durability.md`;
`docs/TECHSPEC/07-exports.md` §18.8 for where each artefact lives).
