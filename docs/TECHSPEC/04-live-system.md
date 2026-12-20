<!-- Component of docs/TECHSPEC.md. See the index for the status. -->

§17.9 is in `07-exports.md`; §17.12 is in `10-spikes.md`; §17.13 is in `09-decisions.md`.

The whole component is **normative**; the deployment shape is in `00-deployments.md`.

## 17. The live system — database, remote site, and sync

Status: **normative**; the deployment shape is in `00-deployments.md`. Nothing
is implemented yet. It changes
the storage authority: the database becomes the system of record and the
plain-text archive becomes the nightly export.
The archive's longevity guarantees are unchanged — it is still the thing a
reader opens in 2046 — but it is no longer the only copy the software
writes.

### 17.1 The forces, and what exists today

**As built today.** One FastAPI process serves the app, the API and the
gated projection, and reads the archive disk directly for the review APIs.
A separate worker process runs the pipeline. The browser reads
`app/data` JSON for browsing and live APIs for review. Writes are
archive-first, then `publish` rebuilds the whole projection. There is no
database. Concurrency is a process-local `RLock` plus a check-then-write
store, with the server, the worker and the CLI all writing the same trees.
The `Outbox` exists but has no production caller, and per-line transcript
edits live only in browser `localStorage`. The result: no remote write
path, no cross-process safety, and review state split between files and
browsers.

**The forces the new architecture must satisfy:**

- The archive must remain readable, greppable and diffable without this
  software. That is the product's soul and the no-PII guard's layer.
- The family needs structured behaviour that files do badly: concurrent
  edits, review state, relations, queries, a queue.
- The scanner, the full-resolution originals and the big disk live on one
  laptop, which is sometimes off.
- The remote website must keep working while that laptop is off,
  including accepting edits.
- An edit made remotely must reach the plain-text archive without a
  bidirectional merge.
- **View images** may leave the house; full-resolution originals may not. A thumbnail-only remote site is not acceptable.
- Backup and export run nightly, with retention — not continuously.

### 17.2 The shape

One writer, two read surfaces, one export.

```mermaid
flowchart LR
  subgraph Home["Home laptop — sometimes off"]
    direction TB
    Scanner["Scanner<br/>FF-680W"]
    Worker["Pipeline worker<br/>classify · orient · read<br/>rows · transcribe"]
    Service["Loft service<br/>API · auth · write seam"]
    DB[("loft.db — SQLite<br/>system of record")]
    Sync["Sync agent<br/>pull · apply · publish"]
    Export["Exporter<br/>nightly archive + dump<br/>+ retention"]

    Scanner --> Worker
    Worker -->|"page readings, rows, drafts<br/>via the write seam"| Service
    Service -->|"transactions"| DB
    Sync -->|"applies commands via the seam"| Service
    DB --> Export
  end

  subgraph Disk["Big disk — attached to the laptop"]
    direction TB
    Originals["Full-resolution originals<br/>scans/ · page images"]
    Archive["Plain-text archive<br/>sidecars · content · tables<br/>audit log · manifest"]
    Dumps["Nightly DB dumps<br/>+ snapshots"]
  end

  subgraph RemoteSite["Remote — static app + Cloudflare backend"]
    direction TB
    Static["Remote static web app<br/>HTML/JS/CSS · no server code"]
    Backend["Cloudflare backend<br/>Worker + D1"]
    Snapshot["Read model<br/>R2 dated releases + manifest"]
    Outbox["Outbox table<br/>D1, keyed by UUID"]
    Media["Cloudflare R2<br/>view images (readable)"]
    Auth["Google OAuth<br/>Worker sessions"]
    Model["Cloudflare AI Gateway"]

    Static -->|"reads read model"| Snapshot
    Static -->|"writes command"| Backend
    Static -->|"fetches images"| Media
    Static -->|"sign in"| Auth
    Backend --- Auth
    Backend -->|"model calls"| Model
    Backend --- Outbox
    Backend --- Auth
  end

  LAN["Browser on the LAN"]
  Remote["Browser / phone, anywhere"]

  Worker -->|"originals"| Originals
  Export -->|"writes"| Archive
  Export -->|"writes"| Dumps
  Originals -->|"originals (full-res on LAN)"| Service
  Sync -->|"publish read model"| Snapshot
  Sync -->|"upload derivatives"| Media
  Outbox -->|"drain"| Sync
  LAN <-->|"read / write"| Service
  Remote -->|"read model<br/>write command"| Static
```

The rule in one sentence: **the laptop writes the database and publishes a
read model to R2; the remote is a static app that reads it
and writes commands to the backend's outbox; the big disk receives the
nightly human archive and operational backup.** The full deployment table is
`00-deployments.md`.

### 17.3 The components

| Component | Lives on | Owns | Never does |
|---|---|---|---|
| **Loft service** | laptop | the local archive/API host, auth, the write seam, DB transactions | write off-site or run a model engine |
| **LiveStore** (`loft.db`) | laptop internal disk | the system of record: domain records, review state, pipeline state, asset catalog, audit log | hold image bytes |
| **Worker** | laptop | scanner pickup, classify, orient, read, rows, transcribe; writes results through the seam and originals to the disk | serve HTTP |
| **Sync agent** | laptop | pulls the outbox, applies commands through the write seam, publishes the read model and derivatives | write the archive or open the DB directly |
| **Exporter** | laptop | nightly operational backup, human archive, verification, retention | serve reads |
| **Archive disk** | big disk | full-resolution originals; the human archive; the operational backup | be written by the app |
| **Remote static app** | Cloudflare Pages | the static UI; reads the R2 read model; writes commands to the backend; fetches images from R2 | run server code |
| **Cloudflare backend** | Worker + D1 | Google OAuth, chat/identify/re-read calls, the outbox, accounts | write the archive |
| **Snapshot** | R2 | the current dated release and its manifest | be the only copy |
| **Outbox** | D1 | immutable commands keyed by UUID | be edited or deleted |
| **Derivative store** | R2 | the view images (readable, row-checkable) | hold originals |
| **Browser** | LAN or anywhere | reads; writes; optimistic pending state; a local outbox while the backend is down | be the source of truth |

**Object model.** The domain nouns do not change: `Item`, `Person`,
`Place`, `Org`, `Theme`, `Relationship`, `Document`, `Page`, `Row`,
`Word`, `Transcript`, `Memory`, `ReviewChat`. The infrastructure nouns are
`LiveStore` (the SQLite store), `Command` (one immutable remote intent),
`Outbox` (the durable queue of commands), `Snapshot` (the published read
model), `SyncAgent` (pull–apply–publish), `Exporter` (the human archive
materialiser and backup), `Rebuild` (the rebuild), `Derivative` (one
view image), `Asset` (the catalogued original or derivative),
`RemoteApp` (the static UI) and `Backend` (the managed dependency).
The aggregate is `Records`; the `Exporter` is the plain-text
materialisation, not the live store. The noun ownership is
`00-deployments.md`.

### 17.4 What lives where

| Capability | Laptop | Cloudflare backend / static app | Big disk |
|---|---|---|---|
| Authoritative writes | ✓ (only) | — | — |
| Browse / search (LAN) | ✓ | — | — |
| Browse / search (remote) | — | ✓ static app reads the R2 release | — |
| Transcript edit / confirm | applies | static app writes a command to the Worker | confirmed text only |
| Row drawing | applies and re-reads | static app writes a command | working state (not archived) |
| Add story / memory | applies | static app writes a command | confirmed text only |
| Identity decisions | applies | static app writes a command | confirmed only |
| Photo upload | pulls original | browser uploads to R2; the laptop pulls | keeps original |
| Scan · classify · orient · read · rows · transcribe | ✓ | — | reads originals |
| Full-resolution images | serves on LAN | — (never stored) | stores |
| View images | generates | served from R2 (readable and row-checkable) | — |
| Read model | produces | R2 publishes a dated release | — |
| Remote re-read | — | Worker transcribes corrected rows from the view image | — |
| Remote command queue | drains | D1 outbox | — |
| Operational backup | produces | — | stores |
| Human archive | produces | — | stores |
| Retention / trim | ✓ | — | ✓ |
| Auth | LAN session | Google OAuth (the Worker's session) | — |

The two deliberate omissions: **no pipeline work off-site** (it needs the
scanner and the originals), and **no full-resolution originals off-site**.
The second line needs stating precisely. The scan pixels stay home except
while an upload is in flight. The *text* — transcripts, stories, memories,
the review chat — is the intimate content, and it does live in the managed
backend behind family auth. There is one view image per page. It must be legible enough to read and to
check rows on; the row check sets the resolution. There is no separate
higher-resolution review copy and no thumbnail-only tier; the app's
card/list preview is a rendering detail.

### 17.5 Write paths

**Normative for the remote command flow.** The transaction that applies a
command is `05-schema.md` §18.5; this section does not restate it.

**W1 — at home, on the LAN.** Browser → Loft service → one SQLite
transaction → one change (one or more events) → read model marked dirty. The
response is sent after the commit, never after a projection rebuild. A
background publisher coalesces the dirty marks and writes a new dated release
to R2, manifest last, off the request path. This is the fast path and the only path that writes
domain state directly.

**W2 — the scanner and pipeline.** Scanner → big disk → worker → the
service's local API → write seam → SQLite (batch, page reading, rows, draft
transcript), with derivatives on the disk. The worker never opens the
database; it is the only producer of machine state. Originals are never
copied off-site. It owns the draft fields and humans own the confirmation
fields, which is what keeps them from fighting. The split is
enforced in the schema, not by convention: a re-read refuses to replace
a human row set newer than its input (`page_rows.source`, `pages.revision`),
instead of deleting the reviewer's corrections.

**W3 — remote.** Browser → the static app → the Cloudflare backend's D1
outbox (one immutable `Command`) → `202` with the command id. The author
sees the edit immediately as pending; everyone else sees the published read
model.

Commands are classified, because they are not one kind of thing:

| Class | Examples | Apply |
|---|---|---|
| **State** | transcript edit, story save, row lines | one `BEGIN IMMEDIATE` transaction; the guard is the typed table's UPSERT with `WHERE version IS :base` (`pages.revision` for a page and its rows); zero rows means stale |
| **Append-only decision** | identity attest/pending/delete, review decisions | append the decision and apply it (last wins); no version predicate, per the 2026-10-21 user ruling. The review's responses; the record status they write is the one mapping in `05-schema.md` §18.2 |
| **State + machine work** | "rotate this page", "re-read this page", "identify this document", an import-review message that calls a model | the transaction records the intent and inserts a `jobs` row; the worker runs outside the lock; its result is a second transaction |
| **Bytes** | photo upload | the staged object is recorded as an `Asset`; the laptop pulls, re-hashes, writes and derives |

**No transaction spans a model call, a file write, or a network hop.**
That is what keeps the write lock from being held for a page read.

The laptop's sync agent pulls the outbox and applies each command
**through the service's local API and write seam** — never by opening the DB
itself — so validation cannot be bypassed. It advances one
`sync_state.applied_through` cursor, and it uses the `command/applied`
event as the idempotency marker. The marker is not redundant with the
cursor: a decision has no version predicate, so a crash after the decision
append and before the cursor advance would otherwise apply it twice. The
outbox is a permanent append-only log, not a queue that is consumed.

The sync agent's service routes are service-token gated like the Worker's:
`POST /internal/commands/apply` applies one command idempotently through the
write seam, and `GET`/`POST /internal/sync/cursor` read and monotonically
advance `applied_through`. `loft sync` drains the outbox and records each
command's result (`applied`, `parked` or `rejected`) back to D1. The transcript
mirror pulls `GET /internal/messages?since=` from the Worker and applies each
row through the service's `POST /internal/messages/apply`, advancing
`messages_through` through `GET`/`POST /internal/messages/cursor` only after
the row's canonical `review_messages` write committed. Each pulled row carries
its D1 session's kind so a first mirrored message creates the local session
with that kind rather than a default.

```mermaid
sequenceDiagram
  autonumber
  actor R as Remote reviewer
  participant C as Remote static app
  participant B as Cloudflare backend
  participant P as R2
  participant O as Outbox table
  participant L as Laptop sync agent
  participant S as Loft service
  participant D as SQLite
  participant X as Exporter

  R->>C: edit transcript (base entity_version 12)
  C->>B: insert command (Worker API)
  B->>O: store {uuid, base 12}
  B-->>C: stored
  C-->>R: 202 accepted (pending)
  Note over R,B: the author sees it as pending; others see entity_version 12

  L->>B: pull outbox since applied_through
  B-->>L: commands
  L->>S: apply command
  S->>D: BEGIN IMMEDIATE · UPSERT items WHERE version IS 12
  alt one row changed
    D-->>S: commit + event(s)
    S-->>L: applied
    L->>L: advance applied_through
    L->>P: upload release + write manifest last
  else no row changed
    S-->>L: stale
    S->>D: command/rejected (retryable)
    Note over P: the next read model carries the parked list
  end

  X->>D: nightly read of changed records
  X->>X: next sidecar and content versions + manifest
```

**W4 — uploads.** Browser → the static app → **R2 (staging) first**; then an
outbox command referencing the object and its sha256. The laptop pulls
the object, re-hashes it, writes the original to the big disk, generates
derivatives, and records the asset. The staged object is deleted after the
laptop confirms. This is the only path by which a new original can enter the
house from outside; the staged copy is encrypted at rest and has a short
lifetime.

The invariants:

- **One host writes.** Every write goes through the Loft service on the
  laptop, inside a `BEGIN IMMEDIATE` transaction. The worker and the sync
  agent are clients of that seam, not second writers.
- **Idempotent.** A command whose UUID already has a `command/applied`
  event is a no-op. The event log is exported and restored, so replay
  after a restore is safe.
- **Version-checked atomically.** The guard is the typed table's
  conditional UPSERT with `WHERE version IS :base`; a zero-row result is a
  stale command, never a Python read-check-write. A stale command is parked
  as `parked`.
- **One entity version, one export cursor.** `entity_version` moves only
  on a state change and is the command base; `exported_through` is the
  global event seq the archive has materialised. Exporting never touches
  `entity_version`, so it cannot staleify a command.
- **No lock across slow work.** No transaction spans a model call, a file
  write, or a network hop.
- **Audited.** Every applied command writes one change — one or more
  `events` rows — carrying its `command_id`.
- **One direction.** Remote → laptop is the outbox; laptop → remote is the
  published read model.

### 17.5.1 The remote API

**The public surface is resource-oriented.** One hostname (D41); the Worker's
Google session authenticates, and it takes the actor from the account, never
from the body. A write is a request about a resource, not a command
envelope; the command is the internal outbox row the Worker writes.

| Endpoint | Body | Outbox kind |
|---|---|---|
| `PUT /api/pages/{page_id}/rotation` | `{rotation: 0\|90\|180\|270}` | `page.rotation` |
| `PUT /api/pages/{page_id}/row-texts` | `{texts: {ordinal: text}}` | `page.row_texts` |
| `PUT /api/pages/{page_id}/correction` | `{lines: [...]}` | `page.correction` |
| `PUT /api/pages/{page_id}/ticks` | `{ticks: [{ordinal, checked}]}` | `page.ticks` |
| `POST /api/pages/{page_id}/reread-requests` | `{lines: [...]}` | `page.reread` |
| `PUT /api/documents/{document_id}/review` | `{outcome: confirmed\|rejected\|deferred, note?}` | `document.review` |
| `DELETE /api/documents/{document_id}/review` | — | `document.reopen` |
| `PATCH /api/items/{item_id}/refs/{ref_id}` | `{decision: attested\|estimated\|pending\|delete, basis?, confidence?}` (`estimated` carries `{text, by, when, note?}`; the others carry the basis/confidence pair) | `identity.decide` |
| `PUT /api/items/{item_id}/story` | `{text}` | `item.story` |
| `POST /api/review-sessions/{session_id}/start` | `{}` | — (returns the current attempt's transcript lines) |
| `POST /api/review-sessions/{session_id}/messages` | `{text, person_id?}` for a review turn, or `{role, text}` for one app-rendered line | the D1 session log |
| `POST /api/review-sessions/{session_id}/decisions` | `{person_id, decision: attested\|estimated\|pending\|delete, basis?}` | `review.decide` |
| `POST /api/items/{item_id}/identify-requests` | `{}` | `item.identify` |
| `POST /api/uploads/sign` | `{sha256, mime, size}` | — (a signed PUT URL) |
| `POST /api/uploads` | `{sha256, mime, size}` | `asset.upload` |

The app calls `/uploads/sign`, uploads the bytes to `staging/<sha256>`, then
calls `/uploads`; the command is created only when the object exists. There
is no `uploads` table and no staged outcome.

`POST /api/review-sessions/{session_id}/messages` logs the reviewer's line in
D1 with the `Idempotency-Key` as its request key; a retry returns the existing
row without running the model again. When the session names a person, the
Worker runs the import-review investigation against the published facts and
appends the assistant row (with its trace in `thinking`); with a `role` it
records an app-rendered opening or claim without a model call. `POST
/api/review-sessions/{session_id}/start` returns the current attempt's lines
(the published attempt plus pending D1 lines) so a re-render never duplicates
the transcript. `POST /api/review-sessions/{session_id}/decisions` queues the
person determination as a `review.decide` command for the laptop's write seam,
appends the receipt line to D1, and answers the projected person, receipt and
remaining pending count; the laptop applies the resolution and session decision
in one change (`loft/live/outbox/review_commands.py`). `GET /api/imports` and
`GET /api/imports/{id}` serve the release sessions with the caller's pending
review decisions overlaid, and `/api/people` carries the caller's pending
item.identify proposals and review decisions. `POST
/api/items/{item_id}/identify-requests` runs the identification pass against
the published transcript and identity tables, then queues its proposed people
and places as an `item.identify` command for the laptop's write seam; an
already-identified document (including one with a pending `item.identify`
command) answers without a second model call. `GET
/api/items/{item_id}/identification` is the read resource for the identify
walk: the release item with the caller's pending `item.identify` and
`identity.decide` commands overlaid, the records its refs name, the document
claims (`worker/src/identify/document_claims.ts`) and the pending count.
`PATCH /api/items/{item_id}/refs/{ref_id}` queues the decision and answers the
projected receipt (`kind`, `entity`, `message`, `pending`) beside the
operation. The app calls these routes on the remote site; the LAN server keeps
the `/api/identify/...` routes for the local surface.

`page.rotation` is the applied orientation relative to the original. The
command carries the desired absolute; if the page's rotation already equals
it, the command is a no-op and marked applied. The apply writes the rotated
derivative, then one transaction updates the page and the row set (rotation
and boxes); the text re-read follows. The rule is `03` §16.16.

`POST /api/pages/{page_id}/reread-requests` is the state-plus-model write:
the publisher must have released the page's reading (with its words) and view
image. The request carries the reviewer's drawn row lines and `If-Match`; the
Worker builds the corrected rows with the shared TS row-adjust engine, reads
the one published view image (`media/<sha>`) and calls the VLM with the
corrected row bands, then queues `page.reread` with `{lines, texts}` and
`base_version` = the published page revision. No original is read or served.
The command apply is one base-guarded change on the laptop: it rebuilds the
rows with `Rows.adjust` from its own words, checks the texts cover rows
`1..N` exactly, and records the drawn-lines blob and the new reading
(`box_source: rows-adjusted`, `corrected` = the blob's sha, rows `human`) in
the same transaction — a stale command parks and leaves a later human
correction untouched.

**Headers and responses.**

- `Idempotency-Key: <uuid>` on every write. A retry with the same key
  returns the first result; it never writes a second command.
- `If-Match: "<version>"` on a state write. The Worker compares it with the
  published entity version (the page's `revision` for a page's row texts,
  correction, ticks or remote re-read); a mismatch is `412 Precondition Failed`.
- `202 Accepted` plus `Location: /api/operations/{id}`. The laptop applies
  asynchronously; `GET /api/operations/{id}` reports `pending`, `applied` or
  `parked`, with the reason. The request never waits for the laptop.
- Errors are `application/problem+json` (RFC 9457): `400` shape, `401`
  unauthenticated, `403` outside the family, `404` unknown, `409` conflict,
  `412` stale, `422` semantically invalid.

**What the Worker validates.** The actor, the endpoint's schema, that the
referenced ids exist in the published release, and that `If-Match` equals
the published version. It does not apply domain rules; the laptop
re-validates on apply and is the authority. A command the laptop cannot apply
is parked with its reason, listed under its author.

**The outbox is internal.** `kind` and `payload` are the laptop's work item;
the client never sends or sees them. The mapping above is the contract
between the API and the drain. The D1 DDL is `05-schema.md` §18.13.

**Auth routes.** `GET /auth/google` starts the flow, `GET /auth/callback`
verifies the ID token and sets the session, `POST /auth/logout` revokes it.
An uninvited email gets `403` and a log line.

**The laptop's internal routes.** A Worker service token (bearer) gates
`GET /internal/outbox?since=`, `POST /internal/outbox/{id}/result`,
`GET /internal/messages?since=`, `GET /internal/accounts?since=`,
`POST /internal/accounts`, `POST /internal/accounts/{id}/person`,
`POST /internal/accounts/{id}/disable` and
`POST /internal/accounts/{id}/enable`. They are not part of the public API.
The accounts list's `since` cursor is the row's `updated_at` (inclusive; the
mirror is idempotent).

### 17.6 Read paths

- **LAN.** Loft service → `LiveStore`. Always current.
- **Remote.** The static app reads the release through the Worker, which lists
  the releases and reads the newest folder with a manifest from R2, plus an
  overlay of the caller's own
  pending commands, so an author
  sees their edit before it is applied. The read model is republished after
  each drain and on a schedule; it carries `published_at`, and the UI shows
  its age and the count of pending commands.
- **Review payload.** The release's review half is the open claims (`00`
  §The read model, "What a release carries"). A confirmed document is read
  from browse; a reopen command creates a claim. The Worker serves the half as
  `GET /api/review` and each open document as `GET /api/documents/{id}`; the
  caller's pending confirmation hides its claim, and a pending reopen adds the
  reopened document and claim to the overlay until the laptop applies it.
- **Parked commands.** A command that cannot apply is listed in the remote
  UI under its author, with its payload and the newer version it collided
  with. It is not reduced to an anonymous count.
- **Media.** The Worker serves the view images at `/img/<sha>` on the app's
  own origin (content-addressed, immutable-cached; no CORS, no signed URL). A
  request for an original on the remote site is refused with the honest
  answer: the original is in the house. The LAN serves originals normally.
- **Search.** SQLite FTS5 in the live DB; the index is part of the published
  read model, so remote search works on the published state.

### 17.6.1 The remote model work

The Worker runs the model-driven flows while the laptop is off:

| Flow | Context | Result |
|---|---|---|
| **Import-review chat** | the conversation + the published facts (objects, transcripts, identity tables); a read-only tool set (get person/place/item, search, get loft/document/transcript) | messages in the D1 session log (mirrored); decisions as `review.decide` commands |
| **Memory-capture chat** | the narrator's page, the current draft, the published facts | messages and the memory draft/save, queued |
| **Identify** | the document's transcript + the published identity tables; no scan | proposed people/places, queued |
| **Remote re-read** | the reviewer's drawn lines + the published reading words; the view image; the corrected row bands | the corrected rows' text, queued as `page.reread` |

**Identify reads the transcript.** The scan is not sent; the transcript is
the evidence.

**The remote re-read.** The app sends the drawn lines (`POST
/api/pages/{page_id}/reread-requests`, `Idempotency-Key` and `If-Match`);
the Worker reads the page's published reading (width, height and words) from
the current release, applies the drawn lines with the shared TS row-adjust
module (the same rules as `Rows.adjust`) to build the corrected rows, and
reads the one published view image from R2 `media/<sha>` — the same image
`/img/<sha>` serves. One multimodal call carries the view image and the
corrected row bands (normalized 0–1000) and returns the per-row text. The
result queues a `page.reread` command (`{lines, texts}`) for the laptop; the
laptop rebuilds the rows with the domain `Rows.adjust` over its own words,
re-validates the text coverage and applies the correction and reading in one
base-guarded change. The initial row generation and transcription stay on
the laptop; only the re-read of an already-published page runs on the Worker.
No original is requested, read or served by the route.

**The facts are the last published release.** The Worker sees the current
dated release, not the live DB; the UI shows `published_at`. The
laptop re-validates every applied result and is the only writer.

**The image.** The remote re-read uses the view image — the same image the
reviewer checks rows on. The one-page comparison (view vs original, per-row
text) is the gate; if the view is not good enough, the page waits for the
laptop. There is no second, higher-resolution review tier.

**The prompts and engine.** The review, identification and remote re-read
prompt text, tool loop, search, claims, identification resolution and row
re-read live once in TypeScript: `worker/src/review/`, `worker/src/identify/`,
`worker/src/reread/`, and their prompt JSON files. The Worker runs that engine
for remote requests against the published release and D1. The one static front
end calls the Worker's chat/identify routes on the remote site; there is no
local front end implementation. For LAN parity the laptop runs the same bundled
modules through the Node bridge (`worker/src/engine_bridge.ts`, built to
`worker/dist/engine_bridge.js`) against live facts and local sessions, with the
Python model transport supplied as a callback. The Python modules under
`loft/pipeline/identify/` and `loft/pipeline/review/` are facades and wire
records over that shared engine — no second copy of the prompt, tools, loop,
search, claims or resolution. The prompt text (system, verdict, decisions,
tools, templates, tool answers, error/warning text and receipts) lives once in
`worker/src/identify/identifier_prompt.json` and
`worker/src/review/prompt_text.json`; the Python LAN tests exercise the same
shared engine through the bridge. The old Python eval routines remain deleted;
the PRD review cases test the Worker engine and evals.

### 17.6.2 The read API

**The reads are resources.** They read the published release, not the live
DB; a read carries the release's `published_at` and the caller's pending
overlay.

| Endpoint | Returns |
|---|---|
| `GET /api/release` | the current seq, `published_at`, the manifest URL |
| `GET /api/batches?limit=&cursor=` | the batch list |
| `GET /api/batches/{id}` | the batch with its documents and pages |
| `GET /api/review` | the open claims and their document strip, with the caller's pending overlay |
| `GET /api/documents/{id}` | the document, pages, review outcome, open claim; rows when open |
| `GET /api/pages/{id}` | the page, reading (rows, boxes, flags), correction, ticks, image URL |
| `GET /api/items/{id}` | the item, content, refs, assets |
| `GET /api/items/{id}/identification` | the document's identification item, records, claims and pending count, with the caller's pending overlay |
| `GET /api/people/{id}` · `/api/places/{id}` · `/api/themes/{id}` | the identity or theme (people include the caller's pending proposals and decisions) |
| `GET /api/items` · `/api/people` · `/api/places` · `/api/themes` (with `limit=&cursor=`) | the collection |
| `GET /api/imports` · `/api/imports/{id}` | import-review sessions with the caller's pending decisions overlaid |
| `GET /api/search?q=&limit=&cursor=` | hits from the published index |
| `GET /api/review-sessions/{id}` · `…/messages?after=` | the session and its messages |
| `GET /api/operations/{id}` | `pending`, `applied` or `parked` |
| `GET /api/me` | the caller's person, role and allowlist state |

**Pagination.** Cursor-based; `limit` defaults to 50 and is capped at 500; the
response carries `next` (opaque) and `total` where it is cheap. The caller
walks `next` to warm the offline cache or stops when the screen is full.
There is no separate bulk `browse` endpoint: "fetch everything" is walking
the cursors.

**Caching.** Release-backed resources carry an `ETag` (the release seq plus
the entity version) and `X-Published-At`; `If-None-Match` returns `304`.
`Cache-Control: private, no-cache` for a live resource; `/img/<sha>` is
`immutable`. The app keeps what it has seen; a new release invalidates by
seq.

**The overlay.** The caller's own pending commands are merged into the
resource they affect, so an author sees their edit before the laptop applies
it. `GET /api/operations/{id}` is the uncached, live status.

**The release is the Worker's source, not the app's.** The app boots with
`GET /api/release` (the current release's timestamp and `published_at`) and then the collections
it needs; the Worker reads the release's JSON from R2 through the binding and
paginates it. The app never fetches the release's JSON directly and never
talks to R2; only `/img/<sha>` is content-addressed and immutable.
`GET /api/release` names the newest complete release and its manifest URL;
`GET /api/release/<path>` serves one manifest-listed file from that release.
The manifest is written last, so a folder without one is never current.

### 17.7 The sync pattern, and the alternatives

The pattern is **single writer + immutable command outbox + materialised
read replica** — a CQRS shape without making the domain event-sourced.
It is the generalisation of the existing "frontend proposes, backend
records" rule, applied to a backend that is sometimes unreachable.

| Alternative | Why it lost |
|---|---|
| **Bidirectional replication** (Postgres logical, two-way Litestream, SQLite sync) | Two writers, conflict resolution, ordering and schema drift. The project's stated bar is that a future maintainer should not have to think hard about whether a race is possible; this fails it. |
| **Folder sync** (Syncthing, Dropbox, Drive) | Moves the append-only discipline to sync-time reconciliation. The `imports-27` collision is the cautionary tale: two writers computed the same next version and one user's words were lost. |
| **CRDT / local-first merge** (Automerge, Yjs) | Good for concurrent text, but the domain needs validation, identity and one audit order; a CRDT still needs a server-side validator, so the complexity is added without removing the writer. Possible later for the transcript text field alone. |
| **Cloud-authoritative database** (Postgres/Supabase live) | The simplest live UX, but the truth moves off-site and the laptop becomes a materialiser; "sync back to the local disk" becomes a replication problem. It is the clean upgrade path if remote freshness ever outweighs local truth. |
| **Remote app server** (the old two-app shape) | A server off-site would only serve the static app's reads and accept its writes — a second deployment, a live attack surface and a second writer, for no domain capability the Cloudflare backend does not already provide. |
| **Remote static app + Cloudflare backend (chosen)** | The static app reads R2 and writes commands to a Worker; D1 holds the outbox and chat state; the Worker's Google session gates the family; AI Gateway holds the model. No server we operate runs off-site. It cannot validate domain writes itself, so the laptop re-validates every command on apply. That is the cost of no server, and it is the shape in `00-deployments.md`. |

The chosen pattern's cost is freshness, and the architecture makes it
visible rather than hiding it: the read model's age and the pending count
are part of the UI, the author's own edits are never hidden from them, and
the laptop's apply is the validation the static app cannot perform.

### 17.8 The data model

The schema concepts are `05-schema.md`; the DDL is `06-schema-ddl.md`. At
the architecture level:

**One truth.** `events` is the append-only log; every other table is a
projection rebuilt from it (`05-schema.md` §18.1). A bad release can add
events but cannot erase the good ones.

**One entity version, one export cursor.** `entity_version` is the
optimistic token a remote command carries. `exported_through` is the global
event seq the archive has materialised. Exporting never touches
`entity_version`, so a nightly export cannot staleify an in-flight command.

**Ownership where the writers overlap.** `pages.revision` and
`page_rows.source` (`machine` | `human`) make the draft/confirmed split a
constraint rather than a convention: the seam refuses a re-read that would
replace a human row set newer than its input, and the projection carries
the check, instead of deleting the reviewer's corrections.

**What moves into the DB** is the whole live state: items, identities,
documents, pages, readings, review state, the asset catalog and the job
queue. What stays on disk is the originals, the derivatives (the oriented
image and the one view image), the human archive, the operational backup and
the nightly dumps (`07-exports.md`).
### 17.8.1 The pipeline stages in the live store

The live store is the pipeline's state; there are no work files. The
reconciler reads these rows through the service, so "done" and "in the
archive" cannot disagree.

| Stage | Live rows | Completion predicate |
|---|---|---|
| adopt / scan | `batches`, `scans`, `pages` | the batch exists and every scan has a page |
| classify | `pages.category` | the page's category is recorded |
| orient | `pages.rotation` + the oriented derivative | the rotation is recorded and the derivative exists |
| read | `readings` (the reading blob), `page_rows`, the page text | the page has a non-empty reading |
| transcribe | `page_rows.text` | every row has text |
| row check | `row_adjustments` (the drawn-lines blob), `page_rows`, `row_checks`, `page_row_links` | the reading's `corrected_sha` matches the adjustments' sha |
| group | `documents`, `document_pages` | a document with pages |
| confirm | `items`, `item_content`, `item_refs` | the item exists and is catalogued |
| identify | `item_refs`, `people`, `places` | the proposals/decisions are recorded |
| review | `review_sessions`, `claims` | no open claim for the origin |

A page's status is derived from these rows (`pages.status` is the projected
value); the rows are the evidence and the projection is rebuildable.

### 17.10 Failure modes

| Failure | Still works | At risk | Recovery |
|---|---|---|---|
| Laptop off | The remote reads the last published read model; remote edits queue; the author sees their own pending edit | No scans, no new derivatives, no export; the read model ages | Nothing lost; the outbox drains on the next run |
| Cloudflare backend down | LAN reads and writes; the static read model and images still load; the browser's local outbox holds the edit | Remote chat and writes | The outbox is durable; the browser retries on reconnect |
| Cloudflare backend lost | LAN works; the static read model and images still load; the laptop's DB remains | Commands not yet pulled | The outbox is exported; the read model and images are rebuilt from the laptop |
| Laptop lost | The big disk and the off-site dump survive | Up to one night of DB writes; originals if the disk is lost | Restore the newest dump, then replay the outbox from the restored cursor; copy originals from backup |
| Big disk lost | The DB and the off-site dump survive | Full-resolution originals unless backed up | 3-2-1 backup is still a separate requirement; the DB does not save the originals |
| Nightly failed or missed | LAN and remote keep working | The archive and its off-site copy age; the DB is still the live truth | Catch-up run on the next start; `last_verified_export_at` and a banner after one missed night |
| Restore to before the cursor | — | Replaying events | The event log is exported and restored, so replay is idempotent; the log records no duplicate |
| Outbox grows for weeks | Everything | Storage only; the log is tiny | The cursor catches up; the outbox is never trimmed |
| Stale command | — | The author's edit | Parked; the author sees it in the remote pending list and resolves against the newer version |
| Partial read-model publish | The previous read model stays current | — | The manifest is written last; a folder without one is not a release |
| Ordering | — | Which command wins | Commands apply in pull order; per-record conflicts are decided by `entity_version`, not wall-clock time. There is no global order, and the UI does not claim one |

### 17.11 Technology choices and security posture

- **SQLite (WAL) for the live store.** A single file, in the Python
  stdlib, no server to babysit, easy to snapshot and copy. Postgres at
  home buys concurrency the family does not need and adds a daemon;
  DuckDB is analytics, not OLTP. The DB lives on the laptop's internal
  disk so unplugging the archive does not break the service. Pragmas are
  part of the decision: `journal_mode=WAL`, `synchronous=FULL` (this is a
  family archive, not a social feed), `busy_timeout=5000`,
  `wal_autocheckpoint=1000`, `recursive_triggers=ON`. No foreign keys; the
  write seam is the integrity check.
- **The remote is a static web app plus a small Cloudflare backend.** The
  static app reads R2; the Worker runs the chat/identify/re-read calls,
  the outbox and OAuth; D1 holds the working state; the Worker's
  Google session gates the family; AI Gateway holds the model. There is no server we operate: the
  laptop's apply is the domain validation the static app cannot perform.
- **The outbox is a D1 table, keyed by UUID.** D1 is durable and managed;
  we run no queue service. The command row
  is immutable, and the laptop's `applied_through` cursor is the progress
  state. It is never trimmed: it is the replay source after a restore, and
  it is small.
- **The read model is a dated R2 release with a final manifest** (`00`
  §The read model).
- **Derivatives are generated on the laptop and uploaded.** On-the-fly
  resizing at the edge would add a service and put the original one hop
  from the internet.
- **Auth is Google on both surfaces; D1 is the authority; SQLite mirrors.**
  The model is `00` §Authentication; the routes are §17.5.1. The home
  service is LAN-only.
- **Search is SQLite FTS5 in the live DB**; the published read model
  carries a client-searchable index. The service probes FTS5 at startup and
  fails loudly rather than silently degrading to no search.

**Security posture.** The Cloudflare backend, D1 and R2 hold the words and
images, so they are treated as trusted-but-limited surfaces, not public:

- Object-storage buckets are private; reads go through the Worker's `/img`
  and `/model` routes behind the session; writes use a server-side credential the
  browser never sees.
- The Worker's session gate checks the account and role; the laptop validates
  a command's schema, actor and role again before applying. A compromised backend credential cannot inject an arbitrary
  domain write.
- Staged uploads have a quota, an allowed MIME set, a sha256 check and a
  short lifetime; the laptop deletes the staged object after the pull.
- The LAN service binds to the LAN, never a port-forward; the static
  site and the Worker are the only public surfaces.
- The laptop's disk is encrypted at rest (the whole corpus now lives on
  it); the nightly off-site copy is encrypted with a family-held key
  recorded with the media, never a vendor key.
- Every write API has a body cap (the existing `MAX_BODY_BYTES` is
  defined but unused); the backend's outbox writes are rate-limited per
  actor.
- `events.actor_id` is a person id (or a reserved system id), resolved
  server-side, not a client-sent string; an account maps an optional login
  to that person.
