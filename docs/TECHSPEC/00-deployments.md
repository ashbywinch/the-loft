# The deployments

> Component of `docs/TECHSPEC.md`. Status: **normative**. This is the one
> statement of the deployment shape; a component that implies a different
> shape is wrong.

There are **four code deployments and four managed services**. No server
we operate runs off-site; the remote backend is a serverless function.

| Deployment | Runs | Owns |
|---|---|---|
| **Local archive service** (laptop) | `loft serve` — FastAPI, `LiveStore`, the write seam, Google auth, the shared TS engine via the Node bridge | the SQLite database, the archive/LAN API, command apply, LAN chat/identify; **not a second engine** |
| **Local OS daemon** (laptop) | `loft work --watch`, `loft sync`, `loft export` | scan pickup, the pipeline, the outbox drain, the nightly human archive and operational backup |
| **Remote static web app** (Cloudflare Pages) | HTML/JS/CSS; the one front end; reads the read model from R2 | browse, the review surface, chat; writes commands to the backend; **no server code** |
| **Remote backend app** (Cloudflare Worker + D1) | one small API: Google OAuth, chat/identify/re-read, command outbox | the working state and the model calls; **no server to operate** |

| Managed service | Role |
|---|---|
| **Google Identity** | the OAuth sign-in; the Worker verifies the ID token and owns the session |
| **Cloudflare D1** | the tiny database: outbox, chat sessions, accounts, auth sessions |
| **Cloudflare R2** | the view images (`media/<sha>`) and the published read model (dated releases, manifest last) |
| **Cloudflare AI Gateway** | the model gateway; the key lives in the Worker |

## The remote backend app

It is a **Worker**, not a server: it holds the model key, accepts commands
into D1, runs the chat, identify and remote re-read calls over the published
facts, and serves the laptop's outbox pull. It does not write the archive; the laptop
is still the only writer of domain state. The static app is separate and
has no server code. It is the piece that makes chat and remote writes work
while the laptop is off: the laptop applies the queued commands and
republishes the read model when it returns.

The Worker's code is `worker/`; `worker/wrangler.toml` carries the `DB` binding,
the `ARCHIVE` R2 bucket binding, the `loft.blueumbrella.net` routes and the
deploy steps, and `schema/d1.sql` is its DDL. Remote code deploys through the
protected `.github/workflows/deploy-remote.yml` workflow (`workflow_dispatch`
on `main`, also called by release tags): verify the exact commit is on `main`
with a successful `build-and-test` check run and CI-run Pages/Worker artifacts,
download those artifacts, deploy Pages and the prebuilt Worker (`--no-bundle`),
then smoke. No deploy step re-runs the test suite or rebuilds either app.
`make build-worker-artifact` (provisioning pinned Wrangler through
`make install-wrangler` into `.tools/wrangler`) builds the Worker bundle once
in CI; `scripts/deploy-worker.sh` refuses local bypasses and deploys the
prebuilt bundle; `scripts/deploy-app.sh` deploys
that staged artifact and refuses a local run unless the owner's explicit
break-glass override and manually supplied credentials are present; there is
no ordinary laptop deploy path. The read model remains a separate gated
`loft publish-read-model` operation because CI has no live database. The static app deploys to the
Cloudflare Pages project `the-loft` with `scripts/deploy-app.sh`; the Worker
routes cover `/api/*`, `/auth/*`, `/internal/*`, `/img/*` and `/health`, and
Pages serves the app shell for the other paths on the hostname. Its secrets are
`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `SESSION_SECRET`,
`WORKER_SERVICE_TOKEN` and `OPENAI_API_KEY` (the AI Gateway token); the public
`OPENAI_BASE_URL` variable names the gateway's compat endpoint. The laptop's
side is `THE_LOFT_REMOTE_URL`, `THE_LOFT_WORKER_SERVICE_TOKEN`, and the R2
uploader's `THE_LOFT_R2_*` keys.
`loft publish-read-model` publishes the dated release; the Worker resolves the
newest complete folder by its manifest and serves `/api/release` and its
manifest-listed files.

## The read model

The remote app's data is published to **R2**, served through **one origin**:

- The app is at `loft.blueumbrella.net` (Cloudflare Pages). The Worker answers
  `/api/*` (commands, chat, identify, re-read) and `/img/<sha>` on the same
  hostname. **The Worker's Google session gates the hostname**; the session
  cookie is first-party, so the app's fetches and its `<img>` requests are
  authorized with no CORS and no signed URL.
- Each publish is a **dated folder**: the laptop uploads the release's JSON
  under `releases/<timestamp>/` and writes `manifest.json` **last**. The
  newest folder with a manifest is the current release; a folder without one
  is not a release. The Worker lists the folders and reads the newest through
  a binding; the app never talks to R2 directly.
- A partial upload never goes live: it has no manifest, so the previous
  release stays current. The publisher reads every uploaded release file back
  before writing the manifest, then calls the Worker's service-token
  `/internal/release` check; only when the Worker serves the candidate release
  does it trim the old folder. A failed upload or verification discards the
  candidate so the previous release stays current. A rollback is a republish
  from the DB.
- **Images are global and content-addressed**, `media/<sha>`, not per
  release; a publish uploads only the shas that are new. The Worker serves
  `/img/<sha>` with `Cache-Control: public, max-age=31536000, immutable` and
  caches the object at the edge (`caches.default`); the browser keeps each
  image after the first view. Repeat views cost neither a Worker request nor
  an R2 read.
- The laptop uses an **R2 API token** for the upload; the outbox pull uses a
  **Worker service token** (a bearer secret). The app shell is on Pages and
  changes rarely.

**What a release carries.** Two halves:

- **Browse:** `index.json` (the cards), `people.json`, `places.json`,
  `orgs.json`, `themes.json`, `transcripts.json`, `search.json` (the published
  search index), `continuity.json` (the last verified export), `batches.json`
  (batches, documents and pages metadata, without row sets) and `media.json`
  (each page and asset to its global view-image sha); it references the
  global view images (`media/<sha>`). The app walks the API's collections
  once to warm its cache; there is no bulk endpoint.
- **Review:** `review/index.json` (the open claims and the batch/document
  strip) and one `review/<document_id>.json` per open document — its pages,
  rows, boxes and flags. A confirmed document is readable from browse; it is
  not republished as a review payload. To correct one, the reviewer reopens
  it: the command creates a claim, and the next release carries the payload.
  The remote review is the pending queue; the reopen's payload arrives when
  the laptop is on.
- **Never:** originals, the event log, the operational tables.

**The model engine is one TS implementation.** The review, identify and
re-read engine lives in `worker/src/review/`, `worker/src/identify/` and
`worker/src/reread/`; the Worker runs it for remote requests against the
published release and D1. The laptop's local service runs the same bundled
modules for LAN requests through the Node bridge (`worker/src/engine_bridge.ts`
→ `worker/dist/engine_bridge.js`) against live facts and local sessions, with
the Python model transport as a callback. The Python modules under
`loft/pipeline/identify/` and `loft/pipeline/review/` are facades and wire
records over that engine, not a second implementation; the prompt text lives
once in the shared JSON files. The old Python eval routines remain deleted and
the Worker's TypeScript tests and evals are the review oracle; the restored
Python review/identify unit suites exercise the shared engine through the
facade.

## Images

The remote site must be **readable and checkable**, not a thumbnail gallery:

- **R2 stores one view image per page.** It is the image the reader opens
  and the image the reviewer checks rows on; there is no separate
  higher-resolution review copy. The resolution is set by the row check:
  if it is high enough to read, it is high enough to check.
- **No thumbnail-only tier.** The app's card/list preview is a rendering
  detail, not a second archive policy.
- **Full-resolution originals stay on the big disk at home.**
- R2's free tier is **10 GB**. The laptop measures the view images and
  sizes them to fit (WebP/AVIF at a resolution that still reads and checks).
  Start at **2000px on the long edge**; the view-image spike measures
  legibility and the archive's page count, then sets the final size. If the
  archive outgrows the budget, the answer is a more efficient encode or an
  explicit product decision — never a thumbnail-only site.

**Images are served by the Worker on the same origin**, at `/img/<sha>`,
from R2. That is one authorized hostname (sign in once), no CORS, and no
signed URL to mint or expire. The immutable cache header plus the browser
cache means the first view of an image is the only one that touches the
Worker.

## Authentication

**Remote:** the Worker runs the Google OAuth flow itself (authorization code,
PKCE, state and nonce); it verifies the ID token and owns a revocable session
cookie. **D1 `accounts` is the family allowlist** — the owner invites an
email, and the first sign-in binds the Google subject to that row. An
uninvited sign-in is `403` and logged. The session gates `/api/*` and
`/img/*`; `/internal/*` takes a Worker service token held by the laptop. The
static app never sees the client secret.

**Home:** the local service uses Google OAuth with the same account list (the
SQLite mirror of D1 accounts) — HTTPS, `HttpOnly`/`Secure`/`SameSite=Strict`
cookies, CSRF, short sessions with server-side revocation, body caps and rate
limits. The home service is reachable on the LAN; a private VPN is the
owner's choice, not part of this architecture. The LAN is not trusted.

**Logins:** D1 is the login authority. SQLite mirrors the accounts for LAN
auth, attribution and backup. The owner invites an account by email
(`loft account invite` writes D1 too when the remote is configured); the
first remote sign-in binds its Google subject; the laptop links the account
to a person (or creates a proposed one) and writes the link back.
`loft account sync` pulls D1's accounts, links each active account to its
matching person (or a proposed one), writes the link back, and mirrors the
linked and disabled rows into SQLite for the LAN gate.

**The LAN's mirror and sessions.** `loft account invite <email> --person <id>`
writes the mirror row (with `link`, `disable`, `enable` and `list` beside it);
the live store's mirror is the LAN gate, so an uninvited or disabled email is
refused with `403` and a log line, and an invited account resolves to its
person through `accounts.person_id`. The cookie carries only a signed session
id and is `HttpOnly`, `Secure`, `SameSite=Strict`. The service keeps each
session's identity and expiry (12 hours) server-side; signing out revokes it
at once, so a copied or old cookie fails on the next request. A restart
invalidates in-flight sessions.

**CSRF, caps and the service token.** Each session binds a CSRF token; the
readable `csrf` cookie carries it and every state-changing request echoes it
in `X-CSRF-Token`, while an absent or mismatched token is refused with `403`
(sign-in flow routes and the health probe excepted). Request bodies are capped
at 4 MiB, and the sign-in endpoints are rate-limited per client. The daemon's
internal surface (`/internal/*`) takes `Authorization: Bearer <token>` with
`THE_LOFT_SERVICE_TOKEN`; an unconfigured, absent or wrong token is refused
before any internal route runs, and `GET /internal/health` is the daemon's
liveness probe.

## The local web service and the local daemon are separate processes

They share one laptop and one database, and **only the service holds it**:

- the **service** is the only process that opens the database; it serves the
  LAN API, the at-home surfaces and the local write seam;
- the **daemon** never touches the database; it scans, runs the pipeline,
  drains the outbox and writes the nightly exports, calling the service's
  local API for every domain read and write.

The service never runs the pipeline. The daemon never listens; it is an HTTP
client of the service on localhost. The two are supervised together: if the
service is down the daemon's projection step waits and retries — the work
files are still written, but no domain write bypasses the seam.
`08-code-organisation.md` is the only code that speaks SQL.

## Nouns, grouped by the deployment that owns them

| Noun | Owner |
|---|---|
| `LiveStore`, `Change`, the event log, the projections, the content store | Local web service |
| Worker, reconciler, scanner | Local OS daemon |
| Sync agent, exporter, retention, derivative generation | Local OS daemon |
| `Snapshot` / read model | Cloudflare R2 (dated releases, manifest last) |
| `Outbox` (commands), chat sessions, accounts | Cloudflare D1 |
| `Backend` (Google OAuth, chat/identify/re-read) | Cloudflare Worker |
| `Derivative` (the view image), `Asset` bytes | Cloudflare R2 |
| `Auth` | Google OAuth (both surfaces); D1 accounts is the remote allowlist, SQLite mirrors |
| `Model` calls | Cloudflare AI Gateway |
| The human archive, the operational backup | Local OS daemon writes; the big disk stores |

A noun that is not in this table does not exist. The `[shape]` decisions in
`09-decisions.md` are the ones tied to this table; the `[domain]` decisions
survive a change of deployment.

## Blast radius

| Change | Revisit |
|---|---|
| The remote backend leaves Cloudflare | `[shape]`: D3, D4, D11, D17, D20, D22; the Worker/D1 adapters; the Google OAuth + `/img` path |
| The managed services are replaced | `[shape]`: D4, D5, D11, D13; the static app's SDK/API calls; the image URLs |
| The auth provider changes | `[shape]`: D37, D38; the OAuth flow, the home Google client, the account mirror |
| The laptop becomes a home server | the deployment table; the daemon/service split; `[shape]` D2, D6, D12 |
| The database is replaced (SQLite → Postgres) | `[schema]`: D1, D7, D14, D16, D18, D27; `05-schema.md`/`06-schema-ddl.md` |
| The code layout moves to `loft/` | `[interface]`: D31–D36; `08-code-organisation.md` |

The domain decisions (D8–D10, D15, D19, D21, D23–D26, D28–D30) are
independent of the deployment shape.
