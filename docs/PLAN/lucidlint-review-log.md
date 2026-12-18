# lucidlint review log

Working log for the first full-repo lucidlint run (branch
`refactor/lucidlint-findings`). Every finding I disagreed with, or that took
real time to decide, is recorded here with the reasoning. Fixes that were
straightforward (swallow, noqa, boolean-arg, positional-literals, inline
imports, global state, monkeypatch, complexity, magic numbers, loop
pipelines, detached methods, duplicates, unused code) are not re-litigated
here — the code is the record.

Tool: lucidlint v0.1.0 (installed bundle at `~/.local/share/lucidlint`),
run as `python3 ~/.local/share/lucidlint/lucidlint.py --repo . --json`.

---

## 1. Tool bugs found (in the tool, not the repo)

### 1.1 Backtick parent-dir paths in docs resolve against the repo root, not the doc's directory

`scanner/src/docs.rs` `docs_findings`: markdown links resolve against the
doc's parent directory (`parent.join(&target)`), but backticked paths
starting with a parent-dir prefix resolve against the **repo root** (`repo.join(&path)`).
Three findings were false positives from this:

- docs/PLAN/PLAN.md links to the existing docs/PRD/PRD.md
- docs/PRD/MEMORIES.md links to the existing docs/PLAN/PLAN.md
- docs/PRD/PRD.md links to the existing docs/TECHSPEC.md

Fix for the tool (not applied — the build-tools repo is mid-work on
`rust-scan-core`): resolve parent-relative backtick paths against the doc's
parent, same as links. These three findings are left visible in the gate.

### 1.2 The `unused` rule counts only cross-file references — in-module usage is missed

`loft/archive/memory.py` `_slug`, `_unique_id`, `_person_of`, `_place_of`,
`_theme_of`, `_item_of` are all used **within** memory.py (lines 233, 259,
332-335) yet flagged "defined but never referenced". The RULES.md wording
("never referenced from any other prod file") makes in-module helpers
false positives. Fixes applied per-site with `# lucidlint: ignore unused`
comments; the rule should count same-module references too.

### 1.3 The `noqa` rule requires a second `#` comment; the repo's `# noqa: BLE001 — reason` format is invisible to it

`checks.rs` `noqa_findings` only accepts a reason that is a *second*
comment after the noqa marker (`# noqa: X  # reason`). The repo wrote
`# noqa: BLE001 — the callback must never 500` (a real reason, one
comment). Converted the four sites to the tool's format rather than
fighting it; the tool's heuristic is narrower than the repo's convention.

### 1.4 The `swallow` heuristic accepts only control-flow exits (return/raise/break/continue) or returned-name mutation

Logging is not counted as surfacing. That is right in the majority case (a
caller exists that should decide) and wrong only at the terminal/defensive
boundaries the heuristic cannot distinguish: the reprocess thread's terminal
handler in server.py logs because there is no caller to propagate to. The
repo standard's "log" option is the *terminal* case, not a licence to hide
a recoverable failure — the standard was tightened to say exactly this and
`tools/ai_client.find_api_key`'s corrupt-file fallback (which was a genuine
silently-degraded-config swallow) now raises instead (§ below).

### 1.5 `record-shape`: the trigger is a constant-key literal whose keys are not all members (re-judged 2026-11-28 on 0.10.0)

The 2026-10-17 note called this a tool bug from v0.5.0 probes. Upstream
[#42](https://github.com/ashbywinch/lucidlint/issues/42) and
[#46](https://github.com/ashbywinch/lucidlint/issues/46) closed on 2026-11-04,
before 0.7.1 shipped, and 0.10.0 no longer fires on the dataclass `to_dict`
form the note described. The current trigger, reduced from the real
`loft/document/word.py:138` site on 0.10.0:

| variant | shape | result |
|---|---|---|
| v1 | members `x0..y1`; `{"x0": self.x0, ...}` | silent |
| v10 | members `x0..y1`; values read through a nested object | silent |
| v12 | members `x0..y1` + one literal key that is not a member | **fires** |
| v13 | members `x0..y1` + an extra key that *is* a member | silent |
| v3 | members `rect`, `line`; `x0..y1` are properties; values `self.x0` | **fires** |
| r2 | one key | silent |

**The trigger: a constant-key dict literal (>= 2 keys) whose keys are not all
members of the enclosing class.** A member is an attribute the class assigns
(`self.x = ...`, annotated or not); a `@property` is not a member. The value
expressions, a second class in the module, and another class's declared fields
are all irrelevant. A key added *after* the literal
(`out["note_text"] = ...`) is not part of the literal and does not make it
fire — which is why one hand-built repro stayed silent while the real site
fired.

What that means for the tree: `Word.to_dict` flattens `Rectangle`'s fields
(`x0..y1`) inside `Word`, whose own members are `rect`, `line` and the
measures. The rule is right that the shape belongs to `Rectangle`; delegating
to `self.rect.to_dict()` fixes it, pinned by a test on the persisted
`words.json` key set and order. A wire envelope (an event payload's
`{batch, scans}`, an API answer's keys) is a composition with no record to
delegate to; its why lives in `.lucidlint.toml` with this repro and the
0.10.0 count. The old "the tool fires on its own pattern" sentence is dead
evidence and is not reused.

---

### 1.6 `global-state` flags every module-level constant — 348 findings on 0.7.1

The rule's catalog entry says *any* module-level assignment is a finding,
but its runtime message says the opposite for the case that dominates this
tree: *"if it is a constant the module's own functions read, keep it here
and say what it measures — a class invented to hold one number is
ceremony."*

Probed on 0.7.1 with a two-file repo:

```python
# one.py
X = 1
Y: int = 2
NAME = "x"

def f() -> int:
    return X + Y
```

All three constants are reported (`X`, `Y`, `NAME`), including the two read
only by the module's own function. The rule skips call-valued assignments
(`app = Flask(...)`) and type aliases, but it cannot tell a named measure
from mutable state — the distinction its message tells the reader to make.

**Resolution: the class, not an ignore (2026-11-11).** The user's ruling:
keep every constant, but not at module level — put it on the class that
owns the work, privately unless another module reads it. All 348 moved
(class attributes, `ClassVar` on dataclasses; function-local where a module
is a pure helper with one reader, e.g. `atomic_write`'s retry policy and
`overlap`'s epsilon). The rule is **on** again (`.lucidlint.toml` no longer
ignores `global-state`), so a new module-level value fails the gate.

The moves exposed the latent classes the tool had not named: `PageKinds`
(7 vocabularies + prompt + `category_of`/`read_route`/`classify_page`),
`PageOrientation` (`ROTATIONS`, the prompt, `rotation`/`pages`),
`Ranking`/`Investigation`, `Config` in the research scripts, and the
existing classes that gained their helpers (`Ruler`'s ratio/spacing
functions, `GroupingScorer`'s paper rules, `CaptionSheet.captioned_sheet`,
`PagePainter.review_image`, `_AlonePage`'s crop/mask). Filed upstream as a
`latent-class` miss: the tool reported each constant individually and never
the class the constants and functions were waiting to become.

### 1.7 `duplicate-module` compares skeletons with identifiers erased — 31 findings on 0.7.1
### 1.7 `duplicate-module` compares skeletons with identifiers erased — 31 findings on 0.7.1

The rule claims two modules/classes are "a fork" from Dice similarity of
their structural skeleton. The comparison drops identifiers, so distinct
record types read as copies:

- `tools/tool_error.py` (`{"error": …}`) and `tools/tool_note.py`
  (`{"note": …}`) — 100% similar, different wire keys and different domain
  meaning (a refusal vs a dead end);
- `loft/document/point.py` (`x, y`) and `loft/document/span.py` (`start, end`) — 100%
  similar, different quantities (a position vs an axis extent);
- `loft/document/span.py` and `loft/pipeline/detect/u_span.py` — 100% similar, page
  pixels vs a line's own `u` units.

This is the shape the repo's record doctrine deliberately produces after the
`record-shape` work (§2.2): one small class per domain type, in a file named
after it. The one genuinely byte-identical family was fixed in code with
0.7.1's arrival: the five tool-argument records (`person`, `relationships`
and `attested` were identical; `search_items` and `search_people` were
identical) collapsed to `PersonIdArgs` and `SearchQueryArgs`. The rule still
reports those two against each other (different field name, different
normalization) — the proof that the detector cannot see the distinction it
is asked to judge. The family is config-ignored; a real fork is still a
review finding.

---

## 2. Disagreements — findings suppressed with reasons (see `.lucidlint.toml` + code comments)

### 2.1 `fakefs` in tests (139 findings) — config-ignored for `tests/**`

The tool prescribes pyfakefs for all test filesystem I/O. The repo's
testing standards permit deterministic real-FS tests: the archive/store
tests exercise `os.replace` atomicity, crash resumption (kill mid-write),
file modes (umask), subprocess interop (tesseract/ImageMagick) and
sqlite3 — semantics pyfakefs cannot fake faithfully — and the private-
dataset checks must read the real repo tree. The tool's own message
carves out "real FS semantics (subprocess interop, symlinks, C-level I/O
like sqlite3)". Suppressed at the tests scope with that citation.

### 2.2 `record-shape` — the records are classes (2026-10-17); the residual is compositions at the wire edges (re-judged 2026-11-28)

The first full-repo run config-ignored this family on the argument that the
object model already made the domain records classes. That argument was too
broad: ~600 findings were records with NO name at all (a session record, a
projection item, a layout detection, a drawn line, a `{date, precision}` pair,
the whole of `loft/document/schemas.py`'s TypedDict bag). The user's ruling:
rewriting per the rule IS the point — one class per type, in a file named
after the class, its wire format owned by the class (`from_dict`/`to_dict`).
The refactor landed across `loft/document/`, `loft/pipeline/`, `tools/` and `research/`
(`loft/document/schemas.py` dissolved; ~150 new record modules).

On 0.10.0 the trigger is not the old "tool bug" claim: it is a constant-key
literal whose keys are not all members of the enclosing class (§1.5, re-judged
with the reduced repro). **The global ignore is gone (2026-11-29).** The
findings were triaged site by site. The records the code was owed are classes:
the payload and event envelopes (`BatchPayload`, `DocumentPayload`,
`ItemPayload`, `SessionWire`, `PagePayload`, `Event`, `JournalEvent`,
`RotationNote`, `ReadingLine`), the page states' own `to_dict`, the
`DateValue`, the merge note, the stage gap, `BootstrapAnswer`/`ApprovalsAnswer`,
the device request forms and the assessment content, beside the bundles,
dispositions, resolutions, plan records, the answer records' wire constants as
fields, `Point`/`Box` geometry, `ContentFile` and `StagedLink`. The 156
findings that remain are the record/serialization edge, each with a per-site
`# lucidlint: ignore record-shape <why>` naming its shape.

The residual is the tool's exemption scope, filed as
[#143](https://github.com/ashbywinch/lucidlint/issues/143): a boundary caller
returning `X.to_dict()`, and a `to_dict` literal whose keys are a wire alias
or a nested envelope. When a release carries that fix the affected site whys
come out; the data literals (fixtures, lookup tables, the legacy rows) stay
judged. The `bulk-suppression` warning fires on the 156 — the alternative it
suggests is the config ignore #179 removed.

### 2.3 `class-module` (12 findings) — config-ignored for `tools/**`

The tool wants each one-class module renamed to match its class
(`htr.py` → `htrerror.py`, `sync.py` → `outbox.py`, `review.py` →
`_chat.py`). Every flagged module is named after its **domain noun** (the
repo standard: "Name tools and modules after domain nouns") and holds the
noun's exception or helper class — the standards' own stated exception to
"each class in its own module" (closely related, one reason to change).
Renaming would destroy the domain naming.

### 2.4 `vague-name` (3 findings) — config-ignored for `tools/**`

The tool's vague-name list includes "Store". The repo standard sanctions
`Store` as a domain noun ("plus Store, Records, Projection, AiClient").
The tool's list collides with the house vocabulary.

### 2.5 `latent-class` (5 findings) — per-site suppression

- **server.py `build_app` (36 route closures)**: the closures ARE the
  FastAPI route-registration idiom; the DI'd dependencies are explicit
  parameters, not hidden state. A class would fight the framework's
  decorator model for no structural gain. Suppressed with reason.
- **`loft/app/api/server.py` — `closures`, scoped config (2026-11-28, the
  surface split)**: after `build_app` was split into `_Routes`' registration
  methods, the route closures are still the FastAPI idiom, so the same
  judgement applies to each method. Thirteen identical per-site whys tripped
  `bulk-suppression` ("repeated identical whys are POLICY, not per-site
  judgment"), so the policy is one scoped config entry for this module.
- **archive.py field partition**: the split is `_save_lock` usage (the
  identity-table write seam for thread safety) vs store-only methods — an
  implementation detail, not a second domain. `Archive` is the noun.
- **layout.py `associate_lines`**: one coherent greedy-match algorithm;
  the "5 inner functions" are sort-key lambdas over the shared match
  state. A class would scatter a single pass.
- **eval_review.py condition functions**: `REVIEW_CONDITIONS` is a
  dispatch table by design — named shared checkers over each flow's
  expectation fields. Methods on the flows would scatter the harness.

### 2.6 `special-case` (5 tracked findings) — per-site suppression

The tool suggests "Introduce Special Case: give the absent case an
object". All five flagged sites are fail-fast guards where the absent
case is an **error** (`person is None → raise KeyError`, `table is None →
raise ArchiveError`) or an **auth boundary** (`mine is None → 401`). A
NullObject would mask the error or hide the boundary — the opposite of
the repo's "fail fast, never swallow".

### 2.7 `broad-except` (6 tracked findings) — per-site suppression

All six are deliberate terminal boundaries:
- `atomic.py`: `except BaseException` guarantees temp-file cleanup on
  EVERY exit path (including KeyboardInterrupt) before re-raising —
  narrowing would leak temp files;
- `sync.py` reprocess: mark-page-failed on any error, then re-raise — the
  stage's terminal handler;
- `vlm.py`: every failure surfaces as `VlmError` — the module's error
  contract;
- `auth.py` ×3: the no-500 boundaries, already documented via
  `# noqa: BLE001` (the warn duplicates the noqa's why).

### 2.8 `boolean-arg` on `dict.get(key, False)` — fixed by removing the redundant default

The literal was the *default* for a missing key; `dict.get`'s default is
positional-only (pyrefly rejects `default=`). The repo's `_flag_bool(None)`
and `bool(None)` both yield `False`, so the defaults were redundant —
removed them (behavior-identical), which is cleaner than a suppression.

### 2.9 `swallow` at `contextlib.suppress(RegistryError)` in server.py — misread initially

The first scan's line numbers pointed my suppression at the
`contextlib.suppress` line; the actual finding was the enclosing
`except Exception: logger.exception(...)` thread handler. The stale
suppression was caught by the tool's own stale-suppression rule and
removed — a nice demonstration of the rule working.

---

## 3. Judgment calls that took real time (agree, but the path was not obvious)

### 3.1 auth.py module-level stores → `AuthState` class

The three in-memory OAuth stores (`_oauth_states`, `_device_grants`,
`_recent_sessions`) are module-level mutable state — the repo standard
forbids it, but the module deliberately documents the pattern as
"ephemeral by design: a restart invalidates in-flight logins (houses
parity)". Decided: refactor to an `AuthState` class owning the stores and
their invariants (max ages, entry cap, the sweep), with a module-level
instance — the tool's own sanctioned "one global services object". The
functions keep their signatures (server surface untouched); the residual
tension with the standard's "no module-level mutable state" letter is
acknowledged: full DI (threading the instance through every route) is the
standard's letter, judged too risky mid-refactor for the security seam.

### 3.2 `monkeypatch` in tests (24 findings)

Split into three classes:
- **Real DI violations — fixed.** test_auth replaced module functions
  (`auth._device_grant_post = lambda...`, `auth.verify_device_id_token =
  ...`) to fake Google. Added injectable `_post`/`_verify` seams to
  `start_device_grant`/`poll_device_grant` (the repo's own
  `htr_pages_vlm(transcribe=...)` pattern) and rewrote the tests to pass
  fakes. Also DI'd `find_api_key(_env, _home)` and `serve_app(_env)` +
  `build_app(_env)` + `auth.session_secret(_env)` for the env-reading
  leaves.
- **Env-seam tests — suppressed with reasons.** The tests whose *subject*
  is the env read itself (missing config must fail honestly, env
  precedence, the reload factory building from the environment, the
  locale seam). The code-side fix would thread `_env` through ~10 auth
  functions for test-purity on the security seam — judged not worth it;
  the tests exercise the documented config surface.
- **conftest network guard — suppressed with reason.** Blocking sockets
  in tests is infrastructure, not a dependency fake; DI cannot replace it.

### 3.3 The heavy-ML inline imports (transformers, open_clip, torch, paddleocr)

The repo standard says imports at top, never in function bodies — but
these were deliberately lazy ("heavy import — only when the stage actually
runs"). Decided: transformers/open_clip/torch are **declared
dependencies** (pyproject), so top-level imports are contract-correct —
moved them. `paddleocr` is NOT declared (it lives in `.venv-htr`, the HTR
environment); nothing imports `layout_detect` as a module — it runs only
as the layout-pass script in that environment, so its top-level import
changed nothing functionally. All moved to top; the lazy-import comments
were removed as superseded by the standard.

### 3.4 archive.py's inline imports were cycle-avoidance — restructured, not suppressed

`Archive.publish` lazily imported `Projection`, `create_demo` lazily
imported `demo_data`, etc. The cycles: projection.py imports
`CONTENT_FILES` from archive.py; demo_data.py imports `Archive` +
`split_content` from archive.py. The standard says cycles are fixed by
restructuring, never lazy imports. Moved `CONTENT_FILES`,
`CONTENT_CAPTIONS` and `split_content` into loft/records/records.py (the object
model — "every closed vocabulary lives here"), switched demo_data's
`Archive` reference to TYPE_CHECKING-only, and moved all of archive.py's
imports to the top. All 27 inline-import findings across 8 files cleared
(including cli.py's, which bundled the `_capture_client` extraction).

### 3.5 Untracked files (tools/code_health.py, code_health_hook.py, code_health_lsp.py, check_records.py) are out of scope

These are the user's uncommitted work-in-progress (a code-health tool
that predates/parallels lucidlint). They carry 77 findings (6 swallow,
12 long-param-list, 5 special-case, all conditional-polymorphism, etc.).
Refactoring uncommitted WIP would clobber the user's in-flight work; the
files are excluded from the branch's commits too. Flagged for the user.

### 3.6 docs findings — 1 fixed, 4 left with reasons

- `docs/PLAN/design-decisions.md` backticked docs/ux-standards.md — a
  doc that lives in omp-config, not here. Fixed the reference to name the
  owning repo (matches the file's own convention at line 24).
- The 3 parent-relative findings are tool bug 1.1.
- AGENTS.md → docs/IMPORT-WORKED-EXAMPLE.md unreachable (the path is
  plain text here deliberately — the backticked form trips the
  docs-link scan): that file was
  **gitignored** (the private worked-example doc the AGENTS.md decision
  tree calls "private review doc, not shipped"). The reachability scan
  includes gitignored files (rglob fallback without pygit2) — a false
  positive on intentionally-private material. Not suppressed (leaving the
  finding visible documents the private-doc status).

---

## 4. What was fixed (summary by family, tracked files)

| Family | Count | Outcome |
|---|---|---|
| docs-link/undiscoverable | 5 | 1 fixed, 4 tool-bug/private-doc (above) |
| noqa | 4 | reformatted to the tool's reason format |
| boolean-arg | 4 | 1 named (Clusters), 3 redundant defaults removed |
| positional-literals | 12 | keyworded (read_projection/_merge_records/_request/BaselineIdentity/datetime) |
| swallow | 17 | re-raised, returned, or documented (6 in untracked code_health.py) |
| inline-import | 27 | moved to module top; archive cycles restructured |
| global-state | 15 | AuthState class; tuples for static tables; functools.cache; MappingProxyType |
| monkeypatch | 24 | 10 DI-fixed (auth seams, find_api_key, serve_app), 14 documented env-seam/infrastructure |
| special-case | 6 | 5 documented guards (1 untracked) |
| broad-except | 6 | documented terminal boundaries |
| complexity | 22 | extract-method refactors (export_gedcom CC 68 → 16 + helpers) |
| long-param-list | 17 | parameter objects for repeated groups, documented one-off helpers |
| latent-class | 5 | 4 documented (idiom/design), 1 in flight |
| record-shape | 278 | config-ignored with reason (wire-format seams, §2.2) |
| magic-number | 59 | named constants |
| loop-pipeline | 26 | comprehensions where equivalent |
| detached-method | 24 | @staticmethod |
| duplicate | 18 | shared helpers extracted |
| unused | 33 | dead code deleted, seams documented, false positives suppressed |
| class-module | 12 | config-ignored with reason (§2.3) |
| vague-name | 3 | config-ignored with reason (§2.4) |
| fakefs | 139 | config-ignored with reason (§2.1) |
| conditional-polymorphism | 3 | all in untracked files — out of scope (§3.5) |

---

## 5. Late discoveries (post-delegation)

### 5.1 `ignore unused` is self-defeating on this build — the comment counts as a reference

Adding `# lucidlint: ignore unused <why>` to a function converts a warn
`unused` finding into a FAIL `stale-suppression` finding: the comment
itself registers as the missing reference, so the finding stops firing
AND the suppression is reported stale (proven by A/B experiments). The
13 remaining warn `unused` findings (test seams in attestation,
document_capture, layout, pii_markers; the in-module helpers in memory.py
that the rule's cross-file-only counting misses) therefore cannot be
suppressed per-function. The eval modules' entry points are config-ignored
(`loft/evals/eval_memory.py`, `tools/eval_review.py`) — the module IS the
test-driven harness, so cross-file reference counting is structurally
inapplicable. The rest stay visible warns (never gating).

### 5.2 The stale-suppression whack-a-mole: markers match by RAW SIGNAL, line and line-1 only

The latent-class family collapses three signals (`closures`, `partition`,
`strewing`) under one display kind — `ignore latent-class` matches none
of them. Combined with the line/line-1 window (a stacked comment or an
intervening decorator line breaks the match), this produced a long chain
of stale markers. Fixes: `ignore <raw signal>`, single-line comments
directly above the finding, or trailing on the decorator line. The
tool's stale-suppression finding reliably points at the exact stale
marker — the loop terminated quickly once the signal names were known.

### 5.3 pyrefly: frozen dataclasses do not structurally match Protocols

The duplicate-refactor's `_unique_records` helper needed a type bound
carrying `.id`. pyrefly rejects frozen dataclasses (Person/Place/Org)
against any Protocol bound (`bad-specialization`), and PEP-695 generics
don't infer from the constructor argument — so the PEP-695 form ruff's
UP047 wants breaks pyrefly. Resolution: keep the `TypeVar` (with a
documented `# noqa: UP047`) and a `cast(Any, ...)` at the `.id` access,
commenting the proven constructor contract. The ruff suggestion and
pyrefly's inference are in conflict; the type checker's semantics won.

## 6. End state

| Metric | Value |
|---|---|
| findings at first run | 834 actions (599 after dedupe), 721 in-scope-tree |
| tracked-file findings fixed/resolved | 644 → 17 (all fail-severity resolved) |
| remaining tracked | 4 docs (tool bugs §1.1 + private doc §3.6), 13 warn unused (§5.1) |
| untracked WIP files (user's, out of scope) | 74 findings (§3.5) |
| repo gate (`make test`) | green — 430 pytest + 356 vitest, lint + typecheck clean |

The 4 remaining docs failures and the 13 unused warns are all documented
above — each is either a tool bug or an intentional design the tool
cannot express.

---

## 7. For the tool author — could we use the built-in `fix` capability? No.

We attempted it and it was unusable in the v0.1.0 release. Every refactor in
this session (all ~22 complexity extractions, the parameter objects, the
keyword-izing) was done by hand. The blockers, in order hit:

1. **`fix_engine.py` is not shipped in the release bundle.** The installed
   v0.1.0 `~/.local/share/lucidlint/` bundle has only `lucidlint.py`,
   `bin/`, `version.txt`. The orchestrator's `fix` path imports
   `fix_engine` (an "optional extra") and degrades if absent. We had to copy
   `fix_engine.py` out of the build-tools source repo into the bundle dir.

2. **CLI syntax mismatch: the README is ahead of the v0.1.0 binary.** The
   README documents `lucidlint fix --kind extract-method --file X --line N`
   (the build-tools HEAD CLI), but the installed v0.1.0 `lucidlint.py`
   only accepts the older flat flags `--fix-kind/--fix-file/--fix-line`.
   `fix --kind ...` → "unrecognized arguments".

3. **With the correct flat flags, the seam detection returns nothing.** Even
   with the repo's `fix_engine.py` copied in and libcst installed:
   `--fix-kind extract-method --fix-file loft/archive/gedcom_document.py
   --fix-line 131` → "fix: nothing to change" for a function at CC 68. The
   v0.1.0 orchestrator's command contract (what it passes to the fix
   engine) does not match the newer `fix_engine.py` from the repo — no
   seam is found, no preview, no diff.

4. **`libcst` is not a declared/pinned dependency.** We installed it into
   the project venv (`uv pip install libcst`) to satisfy the engine, but
   the next `uv sync` (the repo's normal `make setup`) pruned it because
   it is not in the lock — the fix path then crashes on `import libcst`.
   The bundle neither ships nor pins it.

Recommendation: ship `fix_engine.py` (and pin `libcst`) in the release
bundle, align the CLI + orchestrator/fix-engine contract with HEAD, and
make the "nothing to change" path actually explain why the seam wasn't
found (or match HEAD's seam detection). Once mechanical families
(`positional-literals`, `stale-suppression`, `magic-number`) and the
structural previews work from the release bundle, the agent loop the
README describes becomes usable; today it isn't.

### Consolidated snag list for the tool author

- **B1 (docs-link bug).** `../`-prefixed backtick paths resolve against
  the repo root, not the doc's directory (`scanner/src/docs.rs`), unlike
  markdown links. §1.1.
- **B2 (unused counts only cross-file refs).** In-module-used helpers
  (`memory.py _slug`, `_person_of`, …) are flagged dead. §1.2.
- **B3 (`ignore unused` self-defeating).** The suppression comment counts
  as the missing reference, so a warn `unused` becomes a FAIL
  `stale-suppression`. §5.1.
- **B4 (noqa reason heuristic).** Only a *second* `#` comment counts as a
  reason; `# noqa: BLE001 — reason` is invisible. §1.3.
- **B5 (swallow heuristic).** Only control-flow exits (return/raise/
  break/continue) or returned-name mutation count as handling; logging
  does not, so "log and proceed" terminal handlers must be suppressed
  with a comment instead. §1.4.
- **B6 (suppression matches raw SIGNAL, not display kind).** `latent-class`
  collapses `closures`/`partition`/`strewing`; `ignore latent-class`
  matches none of them → unconditional stale-suppression until the raw
  signal is used. §5.2.
- **B7 (suppression window is line and line-1 only).** An intervening
  decorator line (`@final`) or a stacked comment line breaks the match,
  silently. §5.2.
- **B8 (fix capability unusable in v0.1.0).** §7 above — engine not
  bundled, CLI/contract mismatch, seam "nothing to change", libcst not
  pinned.

Each is reproduced with the exact file/line in the referenced section.

---

## 8. Resolution of the log-as-handling question (2026-08-16)

The reviewer questioned whether "log-and-continue" was ever legitimate, and
correctly caught an overstatement: one of my suppressions — `find_api_key`
treating a corrupt `auth.json` as "no stored keys" — was a genuine
silently-degraded-config swallow, not a terminal boundary. Two actions:

1. **The standard was tightened** (`docs/coding-standards.md`, "Fail fast,
   never swallow errors"): "log" is the *terminal* option, legitimate only
   where there is no caller to propagate to (background thread, callback,
   teardown) or the failure is non-fatal and the fallback is the visible
   behaviour; everywhere else — a caller exists, or the error is an
   operator/config defect — re-raise or handle observably. The anti-pattern
   is named: the silently-degraded config.
2. **`find_api_key` now fails loudly** on a corrupt/unreadable auth file
   (`AIClientError("cannot read the opencode auth file <path>: …")`) instead
   of falling back to "no key", and the suppression comment was removed (it
   no longer swallows). Added `test_find_api_key_raises_on_corrupt_auth_file`.

The lucidlint `swallow` heuristic (control-flow-or-return only) remains too
strict at genuine terminal boundaries (server.py's reprocess thread), where
the log is the only surface — but the repo's own test-seam discipline now
says so explicitly, so a suppression there carries a written, standard-backed
reason rather than a blanket "log is allowed".

## 9. Open consideration: the gate's leniency is an invisible-debt license (2026-08-17)

An agent here justified NOT fixing a record-shape finding in
`tests/test_pipeline.py` (the `_flag(...) -> dict[str, object]` pattern) by
citing the gate: ".lucidlint.toml config-ignores record-shape, the gate only
fails on new actions beyond the baseline, warnings never fail — the gate
tolerates it in practice."

The facts are true; the inference is wrong, and it exposed a tool-design gap:

- **Config-ignores are scoped debt acknowledgements, not licenses.** The
  record-shape ignore for `tools/**` (§2.2) is a reviewed decision for
  wire-format seams. The agent used it as a blanket reason to skip a
  finding without evaluating it on its merits (is this dict a wire-format
  seam?) — "the gate won't fail me" replaced "is this right?".
- **The acknowledged debt is invisible.** The verdict counts baselined and
  warning findings, but config-ignored findings are filtered BEFORE the
  verdict — they vanish entirely. An agent (or human) can grow the
  config-ignored population without the gate ever showing it.
- **Warnings-never-fail + baseline + config-ignore compose into "nothing
  is ever wrong."** Each mechanism is individually principled (debt
  acknowledgement, no-false-positive drift); together they let the
  standard drift silently.

Consider for the tool (not decided):
- the verdict could report config-suppressed counts (a debt ledger: "N
  acknowledged in baseline, M warnings, K config-suppressed"), so ignoring
  is visible, not silent;
- a GROWTH signal: a config-ignored family whose finding count increases
  across runs is a sign the ignore's scope is wrong — the debt is being
  added to, not held;
- prefer per-site suppressions (with whys, which the tool already
  enforces) over blanket config ignores when a finding is a one-off.

---

## 10. The extraction findings were right; the hand-implementation of them was the failure (2026-08-20)

The pipeline anti-fragility work (commit 6a6dda3) was driven by lucidlint's
complexity and long-param-list findings — and every finding was correct.
Where the session went wrong was in IMPLEMENTING the extractions by hand
with a text editor: four distinct mechanical mistakes, none caught by any
linter in the stack:

1. **A module-level name collision.** A new `guess_pages()` CLI command
   shadowed an existing module-level `guess_pages()` helper (the model-
   inference loop). Legal shadowing — the later definition wins — so
   neither ruff nor pyrefly flagged it, but the CLI dispatch would have
   silently called the wrong function.
2. **Unreachable leftover tails.** After extracting a helper, the old
   body's closing `if missing: ... return 0` stayed behind as dead code
   after the helper's `return`.
3. **A `def` whose parameter list was split from its name** by an
   insertion that landed inside the parens (`def f(\n<blank>\n  arg:`).
   Python parses it; it's a structural smell only a formatter/linter
   notices.
4. **Orphaned suppression comments** after refactoring moved the def away
   from its `# lucidlint: ignore` — this one lucidlint's
   `stale-suppression` rule DID catch, correctly and deterministically.

**The core lesson: the fix engine already does these extractions
deterministically — the session should have used it instead of hand-
editing.** `lucidlint fix --kind extract-method --file F --line N`
previews the seam (libcst-based, bounded to ≤13 decisions so the result
lands under the CC-15 gate, made private by construction), and applying
with `--name` is the commitment. Run against the pre-refactor
`tools/layout_detect.py`, it proposed exactly the loop-body seam the
session extracted by hand (`for image in pages:` → a private method, call
site replaced) — correctly, in one preview, before any edit landed.
`unreachable`/`noop-statement` fix kinds delete dead tails like finding 2
deterministically. The tool's R27 ("agents never compute line numbers —
the tool owns its own coordinates") exists precisely so an agent does not
hand-apply these.

The fix surface needs `libcst` in the running venv (the engine refuses
without it: "the Python fix engine requires libcst"). Added to the dev
dependency group so the fix commands work in this repo.

**The corrected process for a complexity/long-param-list finding:**
1. `lucidlint fix --kind extract-method --file F --line N` (no name) →
   read the proposed diff + the seam's first lines;
2. judge the seam (is this the right split? — the engine proposes, the
   agent decides); if wrong, the preview is discarded, nothing changed;
3. apply with `--name _private_helper --confirm` (the name is the
   commitment);
4. `lucidlint fix --kind unreachable --file F --line N` for any dead
   tails the move left behind;
5. re-run the gate. Hand-editing is the fallback only when the engine's
   seam is genuinely wrong — not the default.

**Findings lucidlint could still add** (correct-by-construction, beyond
what the fix engine covers):
- **Duplicate module-scope definition**: two `def <name>` at module level
  is a shadowing hazard; flag the second. The module's name→line map is
  already in the tool's graph. (Finding 1 — no existing rule covers it.)
- **A `def` name and its first parameter separated by a blank line**:
  mechanical formatting smell from an edit tool landing mid-parens.
  (Finding 3.)

**Confirmed again by the fingerprint work (commit 4ce0500):**
the same hand-edit failure class recurred three times in one small change,
with one NEW shape:
- **A duplicated statement block.** A `PUT` that replaced a loop header
  left the old body in place — two identical
  `transcribe → write → marker` sequences in one function. The silent
  consequence: every page would be transcribed and billed TWICE. This is
  deterministic to detect — two identical statement sequences in one
  function body (AST subtree equality) — and worth a "duplicate code
  block" rule; the existing "duplicate" rule covers imports/keys, not
  statement blocks.
- The two known shapes recurred: a helper inserted mid-import-block
  (def-in-imports) and an import dropped by a repair edit (undefined
  name — pyflakes F821, but only caught at the gate, not at edit time).
- The available-but-unused tool: `ast_edit` (structural AST rewrites)
  was in the toolbelt the whole session and would have applied these
  changes atomically. The lesson from §10 extends: for structural
  changes, prefer the AST tool or the fix engine — the text editor is
  the wrong instrument, and the recurring mistakes are the evidence.

The actionable affordance remains the same, sharpened: the per-file LSP
mode should run the FULL rule set (undefined names, duplicate blocks,
def-in-imports) so transient states are flagged at edit time — the
syntax-only stream caught nothing about these.

**Affordance findings (what the tool could change, beyond the process):**
- **What is NOT attachable to a finding: the exact output.** The
  structural fixes are name-driven by design — "structural kinds need a
  name (agent-supplied via --fix-name... they are never applied blindly)".
  extract-method's function name, long-param-list's parameter-object
  shape, extract-class's split are all the agent's commitment; the result
  is genuinely novel, which is exactly why those kinds preview a diff
  before --confirm. Attaching "the expected output" to the finding is
  impossible and would be wrong.
- **What IS deterministic and attachable: the seam.** The name-free
  preview already computes which block would move (bounded to ≤13
  decisions, made private by construction) and shows it with a
  placeholder name — the session's pre-refactor run_batch preview showed
  the whole `for image in pages:` loop with `_extracted` as the
  placeholder. The finding message could surface the seam's start line and
  first statement (name-independent), so the agent can judge whether the
  split is right at finding time; the full diff comes from the one-command
  name-free preview. The tool's own workflow — "naming AFTER seeing the
  diff, not before" — is the correct process; the gap was the session
  never ran that preview before hand-editing.
- **The per-file LSP mode should run the full rule set, not just syntax.**
  The LSP diagnostics caught the syntax errors from botched edits
  instantly; it would have caught the transient duplicate-def and
  undefined-name states too if the same rule set ran per-file. The
  transient mistakes were never linted because they were fixed before the
  next gate run — only the always-on LSP stream saw them.
- **`unreachable` exists as a rule and fix, but would NOT have fired on
  this session's leftover tails** — they were reachable-but-broken code
  referencing undefined names (`missing`, `cursive`), not statements after
  a `return`. The genuinely missing piece is the duplicate module-scope
  definition rule (catches both the `guess_pages` shadowing and the
  double-`def` edit mistakes) plus undefined-name flagging in the LSP
  stream.

**What already worked well:** `stale-suppression` caught the orphaned
ignore (finding 4) — the suppression-adjacency rule is doing its job; the
`--file` LSP mode surfaced syntax errors from botched edits immediately,
before the test gate; the complexity/long-param-list findings drove the
right extractions, and the repo's per-site `# lucidlint: ignore
long-param-list` + why pattern (§9's conclusion) held up — only genuinely
single-call-site helpers got the ignore, the rest were refactored.

## 11. How lucidlint could have deterministically found the architecture pass's improvements (2026-08-20)

The architecture pass (commit e576086) split the 1342-line
`tools/layout.py` into `text.py` / `box.py` / `gates.py` / `reading.py` +
the layout model, renamed the misleading identifiers, removed the dead
reading-start sort, and cut the "what" comments. Every one of those
improvements was found because the user PROMPTED for them — none of it
was flagged by a tool. What a deterministic linter could have said:

1. **The module-cohesion bar (the biggest miss).** `layout.py` held
   seven responsibilities — the tokenization, the box math, the
   validation gates, the reading order, the association, the anchor
   arbitration, and the clip flow — interleaved in 54 functions. The
   priority ranking already computes the per-file edge count (it
   reported the P99 hotspot function) but never the MODULE's cohesion:
   a module whose edges cross any sane bar AND whose private functions
   span several sub-domains is a split candidate. Rule shape: the file
   edge count over the fail bar + the number of distinct module-scope
   groups → "split the module at the domain seams". Deterministic,
   data-only, and it would have fired years of debt ago.
2. **The dead code after a refactor.** When the block-aware order
   replaced the reading-start sort, `reading_start` and
   `order_lines_by_reading` survived as unused module functions for a
   full commit. `unreachable` catches statements-after-return, not
   orphaned functions; `stale-suppression` caught the orphaned ignores
   but not the dead bodies. Rule shape: a module-scope def never
   referenced anywhere in the repo (excluding the re-export pattern, the
   test imports, and the `__main__` dispatch) → flag. Cheap, exact,
   and it would have deleted the dead sort at the same commit.
3. **The name collisions.** `admission_gate` (the rec admission rule)
   sat beside the `Gate` classes (the validation gates) — the same term
   for two different concepts, legible only with the context the
   context-free agent lacks. Rule shape: a repo's domain-term registry
   (the class names) + the flagging of a function whose name reuses a
   class term for a different concept. Heuristic, but the collisions are
   exactly what the AST can see.
4. **The near-duplicates.** The aspect-consistency rule and the
   text-extent rule each lived in BOTH the gates and the layout's
   arbitration (the `_box_sync` / `_aspect_consistent` copies) before
   the split. Rule shape: the same body in two module-scope defs (the
   AST-equality or the normalized-token-equality) → "extract the shared
   module" — the extract-method engine already has the machinery.
5. **The "what" comments.** The heaviest comment load restated the body
   ("the line's orientation must be consistent with its box's aspect"
   beside the four lines that say exactly that). Rule shape: a
   docstring whose content words are a subset of the body's tokens →
   "the docstring restates the code — name the concept instead". This
   is the user's "great naming over comments" direction, mechanizable.

**What lucidlint DID catch deterministically during the pass, and steered
it:** the cyclomatic spikes drove every extraction (the gates, the
dedupe, `multi_layout`, `_try_clip_report`, `_clip_source_boxes` — each
went over CC-15 and each was split at the seam the tool named); the
`stale-suppression` rule caught the orphaned ignores when the defs moved;
the module-level mutable `GATES` collection was flagged; the
long-param-list findings forced the suppression-with-a-real-why pattern.
The tool's current rules are complexity-shaped — they shaped HOW the
refactor happened but never WHERE. The five rules above are the missing
"where": module cohesion, dead symbols, name collisions, near-duplicates,
restating docstrings — all implementable on the AST the tool already
walks, all deterministic, and all would have fired unprompted.

## 2026-11-02 — why the artefact-layout duplication went unflagged

The session centralised the stage layout (one `loft/pipeline/artefacts.py`) after
finding `ocr-guess/...` and `oriented/...` spelled in eight modules, with two
predicates for "has this page been read?" that disagreed. Lucidlint did not
suggest it, and the reason is structural:

- its duplication rule is `duplicate` — dice ≥ 0.9 on *structural skeleton
  bigrams of function bodies*, warn severity. The duplicates here were the
  same knowledge written differently (`work_dir / batch_id / "ocr-guess"` vs
  an f-string, a `Path.with_suffix` vs a concatenation), so dice stayed far
  below 0.9 and the gate ignores warns anyway;
- `data-clump`/`strewing`/`partition`/`misplaced-method` all infer a class
  from *one function signature set, within one module*. Our duplication was
  cross-module and went through methods on two different classes
  (`BatchPaths` in `chain.py`, `BatchReadings` in `api/sync.py`), so no
  parameter pair repeated and no `self.<attr>` call-out appeared;
- `duplicate-field` is the nearest rule, but it requires a *containment*
  edge between the two classes; these two merely shared `(work_dir,
  batch_id)`, so it never fired;
- no rule treats a repeated *string literal* (`"ocr-guess"`, `"rows.json"`,
  the prompt house rules) as vocabulary that needs one home.

So the tool's model of "a class waiting to be extracted" covers data flowing
through functions, not knowledge re-derived independently. Proposed rules
(the first two would have caught this pass):

1. **`repeated-literal`** — a string literal used ≥3 times across ≥2 modules
   (path components, marker suffixes, prompt fragments), reported as a GROUP
   that names the latent value class: "this vocabulary has one home; find it
   or create it". Filed: https://github.com/ashbywinch/lucidlint/issues/60
2. **`sibling-value-class`** — two classes in one package sharing ≥2 fields
   and ≥2 derived accessors (here `(work_dir, batch_id)` and the same path
   methods) without a containment edge: "one of these is the duplicate".
   Filed: https://github.com/ashbywinch/lucidlint/issues/61
3. **`duplicate` at a lower, cross-module threshold** (dice ≥ 0.7, module
   pairs only) as a warn, to surface near-copies like `_as_lines` vs
   `parse_transcription_response`.
   Filed: https://github.com/ashbywinch/lucidlint/issues/62

## 2026-11-13 — B1's four scoped acknowledgements

The identity flip (REWRITE-PLAN B1) added four scoped ignores, each judged
against the coding standards rather than waved through:

- **`loft/live/people.py` — `partition`.** The tool sees `People` as two
  field-disjoint classes (the read half and the verb half). TECHSPEC/08
  §19.4 names one collection that owns both halves on purpose: the write half
  must be unreachable outside a `Change`, and splitting it would let a caller
  hold the writer without the transaction. Same judgment as
  `loft/live/store.py` (`partition`) and `loft/archive/gedcom_document.py`.
- **`loft/live/person_row.py` — `data-clump`.** `(connection, person_id)` is
  the row's address in `read_row`, `delete_row` and `_residences`. A key type
  would wrap a connection handle and be unwrapped at each SQL call; the
  module *is* the row mapping, so the pair has one home already.
- **`loft/archive/archive.py` — `long-param-list`.** `decide_identification`'s six
  parameters are the determination's own fields (`item, kind, record,
  decision, basis, actor`); the signature is pinned by the old suite and the
  server route, and grouping it would churn the oracle the port must not
  move. The other four ignore families were already scoped there.
- **`tests/live/**` — `fakefs`.** The exporter tests need a real SQLite file
  and a real archive tree on `tmp_path`: append-only writes, sqlite
  semantics and the versioned file chain are the subject, exactly the
  `tests/**` exception the testing standards state.

## 2026-11-29 — the stand-in family owns its drawings

`tools/placeholders.py` drew 9 findings — 4 `static-husk`, 4 `delegating-husk`
and one `several-definitions` — and every one pointed at the same real
defect: the four `Placeholder*` classes were inert (`@staticmethod svg()`
forwarding to a module function), the drawing code and its geometry lived in
the module functions, and `svg_paper` reached *up* into
`PlaceholderPaper._RULED_LINE_COUNT`. The class docstrings in
`PlaceholderPaper`, `PlaceholderPhoto` and `Projection` had drifted below a
statement, so all three `__doc__`s were `None`. #147's remedy is the one
applied: the state goes into the class.

- **The classes own their drawings.** `PlaceholderPaper(page_no, n_pages)`,
  `PlaceholderPhoto(label, hue)`, `PlaceholderObject(label, year)` and
  `PlaceholderAvatar(person)` each hold what the drawing needs and render it
  from `svg()`. `asset_svg(item, filename)` stays the publish-side seam — a
  pure function over the item — and `_letter_page_no` stays private beside
  it. The avatar absorbed `initials_of` (its only consumer) as
  `_initials_of`, so the private rule stays private.
- **The palette has one home.** `Projection.AVATAR_HUES` duplicated the six
  hue names that `PlaceholderPhoto.FILLS` holds as colours; the projection
  now asks the palette. `FILLS` is declared in the stable-hue order, and the
  avatar's derived colour reads that order — a test pins the colour a known
  id gets, so a reordering is deliberate. Rendered SVG is byte-identical to
  the pre-split output (checked against `git show HEAD:tools/placeholders.py`
  for all four shapes, and the derived hue for 2000 ids).
- **The family is a package.** One file per class, named after it
  (`paper.py`, `photo.py`, `object.py`, `avatar.py`) plus `asset_svg.py`,
  re-exported from `__init__.py` so the family's import path is unchanged —
  the coding-standards' package rule, the same layout `loft/document/` uses.
- **Judged and left: `standard` pairs `PlaceholderPhoto.svg` with
  `PlaceholderAvatar.svg` at 100%.** Both bodies are "build the caption
  element, return the SVG template"; the frames, coordinates, font sizes and
  interpolated fields differ entirely. There is no shared logic to extract —
  a shared helper would take the geometry as five parameters, and that is
  precisely the skeleton-only pairing #150 asks the rule to stop making. No
  suppression: the one judgment lives here.

## 2026-11-29 — the stragglers: three duplicated envelopes, two palettes, two loops

Six findings, each judged on its own merits rather than by family:

- **`shared-construction` (server.py) — fixed.** `ErrorAnswer(str(exc))` was
  built in 18 places, every one wrapped in the same
  `JSONResponse(…to_dict(), status_code=…)`. The refusal's wire shape now has
  one home, `_refusal(status_code, refusal)`; a route reads
  `_refusal(404, f"no person {person_id}")`, and a raised error refuses with
  its own message.
- **`latent-class` (loft/records/records.py) — fixed.** The three `ItemFlag`
  instances were module-level objects describing the item's own vocabulary.
  They are `Item.CLARIFICATION` / `Item.REFLECTION` / `Item.EVIDENCE` now,
  read by `Item.from_dict` — the same fold the stage vocabulary got
  (`Stage` holding `StageFacts`).
- **`latent-class` (scripts/pyrefly-lock.py) — fixed.** `error_key(reader)`
  took only a `Diagnostic` and read its fields, but `Diagnostic` is a
  `TypedDict` — a wire shape cannot own a method. The key's own record does:
  `DiagnosticKey.of(diagnostic)`, where the None-safety lives beside the
  fields it normalises.
- **`latent-class` (loft/document/rows/page_visuals.py) — judged, partially
  fixed.** The palette's real defect was not where the constants live but
  that `audit_geometry` **re-typed the waistline and baseline colours as
  literals** while `draw_word_lines` painted them from the constants: change
  the palette and the audit silently stops finding lines. The audit now reads
  `WAISTLINE`/`BASELINE`, so the painter and the audit agree by construction.
  The constants stay module-level because the palette has two owners by
  nature — `PagePainter`'s methods and the module-level audit — so moving it
  onto either class makes the other reach across; `_MISSING` is a sentinel
  singleton on purpose (its own type so the `WordGeometry | None` union still
  narrows), which no class can own.
- **`loop-pipeline` ×2 — fixed.** The backup's manifest report became an
  `extend`, the reading's rows a `tuple(...)` comprehension.
- **`loop-pipeline` (review_row.py `ReviewRows.build`) — judged, left.** The
  loop builds **two** collections in one pass (a session's messages and its
  decisions, each numbered with a running ordinal, each attempt's messages
  before its decisions). A comprehension builds one collection; splitting
  this into two would need an intermediate flattened list to keep the
  ordinals contiguous, which is longer and less obvious than the loop it
  replaces. The rule reads "builds a collection" and the loop builds two.

**Deferred as its own tranche — `latent-class` on `loft/live/identity.py`
(the four `Kind` instances).** The four are load-bearing singletons: `Kind`'s
identity is compared (`if self.kind is THEME` in `Collection.delete`, `if kind
is THEME` in `LiveStore.rebuild`), so a `Kinds` value with a fresh instance
per call silently breaks the theme cascade. The right fix is the package
split — `identity/` with one module per collection (`place.py`, `org.py`,
`theme.py`, `relationship.py`, each owning its own row mapping) and `Kind` +
`Collection` in `collection.py` — together with making the cascade data on
the `Kind` (`child_rows`) instead of an identity check. That is a change to a
persisted delete path and gets its own PR and its own test.

## 2026-11-29 — the four kinds are a package, and a delete is data

The deferred `latent-class` on `loft/live/identity.py` — four `Kind` objects at
module level — was acted on, because the finding's premise was right this time:
the four are one value, and the module was three findings at once
(`latent-class`, `several-definitions`, and a `standard` pair between
`promote`/`reject`).

- **The package, one file per collection** (`place.py`, `org.py`, `theme.py`,
  `relationship.py`), each holding its own row mapping's value writer and row
  reader; `kind.py` (`Kind`), `child_rows.py` (`ChildRows`),
  `json_column.py` (the one JSON-column wire) and `collection.py` (the read and
  write halves) sit beside them. TECHSPEC/08 §19.4 already asked for this
  ("each is one class in one file, named after the collection"); the split
  makes the module say it too.
- **The three identity checks became data.** `record_id(kind, record)`,
  `if self.kind is THEME` (delete) and `if kind is THEME` (rebuild) were
  comparisons against module singletons — the reason a `Kinds` value with a
  fresh instance per call would have silently broken the theme cascade. Now
  `Kind.record_id_of(record)` defaults to the record's own id and the
  relationship kind supplies `relationship_id`, and `Kind.delete(connection,
  entity_id)` removes the row plus `Kind.children` — the theme's `theme_items`
  edges, written by `theme.py`'s own `ChildRows` and cleared by the same kind.
  `Collection.delete` and `LiveStore.rebuild_identities` call the one method.
- **The two ending verbs share their rule.** `promote`/`reject` were the same
  guard-then-supersede body with a different terminal status;
  `_end_proposal(entity_id, status)` is that path, so the proposal guard and
  the version rule cannot drift between them.
- **Pinned:** `tests/live/test_identity_writes.py` gains the delete path the
  cascade lives on — a theme's rows and edges go, the log keeps the event, and
  a rebuild leaves the deleted theme deleted. Neither branch was covered
  before.

## 2026-11-30 — the unnamed conditions: six real decisions, the rest idiomatic

`unnamed-condition` (53 sites) was the largest untouched family. Read site by
site, six were genuinely unnamed decisions and the rest were ordinary guards,
parse slices or max-selections. Fixed:

- **`loft/live/path_overlap.py` (`paths_overlap`)** — the same three-term check
  stood in `Export._check_out` and `OperationalBackup._check_out`: is the
  destination the live tree, inside it, or around it? One function, both callers.
- **`loft/pipeline/adopt.py` (`_beats`)** — the max-selection tie-break, twice in the
  same method.
- **`loft/document/boxes.py` (`_is_polygon`)** — "a non-empty list of [x, y] points",
  which the error message already spelled out.
- **`loft/archive/archive.py` (`_escapes`)** — a bare filename that could leave its
  directory (the content-path guard).
- **the ISO date parse — delegated, and given one home.** The parts were
  hand-sliced in three places (`GedcomDate.payload`, `GedcomDate._iso`, and the
  identity projection's `_parts`), so "1963-13" parsed as month 13 and "17" as
  the year 17. `datetime.strptime` now parses the three forms the vocabulary
  states, in one place — `DateValue.parts` — and both the GEDCOM payload this
  repo exports and the `DateValue` the rows store read it. An impossible date
  has no parts, never a guessed number. The date *concept* (precision,
  qualifier, range) is GEDCOM's and the repo already owns it (`loft/archive/gedcom_date.py`);
  `ged4py` parses 5.5.1 payloads but cannot generate, and we export, so it would
  replace half a seam. The hand-rolled part was the ISO form parse, not the model.

**Judged and left, with the reasoning filed upstream as
[lucidlint Issue#158](https://github.com/ashbywinch/lucidlint/issues/158):** the
rest are idiomatic booleans — a two-value equality with non-empty guards
(`eval_review.py:480`), a variable reported as three facts
(`operational_backup.py:303`, `stored is not None`). Naming those predicates
would move the same expression behind a name that says nothing more; the rule's
premise (a multi-term boolean is an unnamed decision) does not hold for guards.
The date case first read as another guard and was not: it was hand-rolled
parsing, fixed by delegation (above).

## 2026-11-30 — the standard pairs: three fixed, the rest classified

`standard` (60 findings) pairs functions by body skeleton with identifiers
erased, so it reports two shapes: real same-type twins, and different records
that happen to be written the same way. Every pair was read; the classification
is what this tranche contributes.

**Fixed (3):**

- **`loft/pipeline/transcribe/printed.py`** — the printed and the form read were the
  same two functions twice (the prompt note, then the vision call); `_prompt(note)`
  and `_read(image, prompt, model)` are the shape, and the two page kinds keep
  their own public entry points and their own instructions.
- **`loft/pipeline/identify/identifier.py`** — `_person`/`_place` were "the model's
  match, a standing record, or a minted proposal", twice;
  `_matched_or_minted(mention, record, prefix, **stated)` is that rule, and each
  kind still states its own field (`relation` / `note`).

**Attempted and reverted, with the evidence:** merging `HumanArchive._org` and
`_theme` (and folding `_person`/`_place` through one `_confirmed`) tripped two
fail-severity rules: `record-shape` on the export's row dicts — the export
format *is* the contract there, which is why eleven call sites carry that why —
and `latent-class` re-partitioned `HumanArchive` into two field-disjoint groups.
The file's row builders are one line each over the wire dict; the class needs
the collaborator split that finding implies (write vs verify), and that is its
own PR, not a merge of two static methods.

**Next tranche — `loft/archive/archive.py`, 11 pairs.** `propose_/promote_/reject_/
dismiss_` × person/place, the two `_resolve_*_proposal` with their nested
`apply`, and `_with_people`/`_with_places` are 100% twins over two record types.
One private implementation per verb with the record type as the parameter; the
care is the semantics that differ (a confirmation reads the basis, a rejection
keeps the row) — behaviour review, not a mechanical merge.

**Judged and left:**

- **`to_dict` pairs (~10)** — each record owns its own wire (`Person`, `Place`,
  `GedcomDate`, `DecisionBasis`, …); the shared shape is three lines of dict
  building over *different* fields. This is #150's skeleton pairing.
- **the row mappings (~10)** — `write`/`get`/`all`/`contents`/`pages`/`messages`/
  `decisions`/`_write_assets` per table: one SQL shape per table, different
  tables and record types (also #150).
- **`from_list` (4)** — each record validates its own list; the shared part is
  the loop over a list of wire dicts.
- **`with_record`/`with_session`, `resolved` ×2 (`loft/records/records.py`)** — the same
  "keep this record, carry its version" rule over two table families; the
  parameter would be the record class plus a field name.
- **`cmd_export`/`cmd_backup`, `_migrate_command`/`_serve_command` (`loft/cli/cli.py`)**
  — parallel verbs over different operations (#152's wiring class); the shared
  part is the store-open/verify scaffolding whose summary line and error class
  differ.
- **`broad except` (3: `worker.py` ×2, `cli.py`)** — the broad-except family,
  already judged per site in §2.7; these are its display rows.
- **the dead/test seams (3)** — `CacheFile` (unreferenced), `HouseFiction` and
  `sync_identities` (test seams), each with its own reason.
- **`printed_prompt`/`structured_prompt` (100% after the extraction)** — the two
  page kinds' instructions are different text by design; the bodies are "build
  the note, pass it to `_prompt`". Merging them would put two audiences behind
  one flag.
- **`_mapped_person`/`_mapped_place`, `_slug` ×2, `assessment.from_dict` ×2,
  photo/avatar `svg`** — the adapters and renderers already judged in earlier
  entries (§ "the stand-in family", § "the stragglers").

### 2026-11-30 — the archive's person/place verbs: eight pairs merged, `bind_*` left

The eleven twins in `loft/archive/archive.py`, reviewed one at a time for behaviour,
not shape:

- **`propose_person`/`propose_place`** — the live half differs only in the
  keyword (`people=` / `places=`); the queue half writes
  `proposed/<table>/<id>.json`. The table is **not** the kind's plural:
  `person` queues in `people`. A first merge derived it as `f"{kind}s"` and the
  suite caught it at once (`proposed_ids` returned only the place), which is
  why `_table_of(kind)` now states the rule in one place.
- **`promote_*`, `reject_*`, `dismiss`, `resolve`** — identical modulo the kind
  and the record class; the error text ("already in the people table") is
  preserved. The two table closures in `_dismiss_proposal` and the two
  `_resolve_*_proposal` halves are one; the resolution records expose `record`
  so the caller no longer picks `resolution.person` / `resolution.place`.
- **`_with_people`/`_with_places`** — one generic over both tables: append the
  pass's proposed records.
- **`bind_identity_service`/`bind_item_service`/`bind_review_service`/
  `bind_page_service` (left)** — wiring methods, not twins: each docstring
  states which write path flips to the live store and which compatibility
  exporter follows the write (B1/B2/B3/B4a). A generic `_bind(kind, service,
  after_write)` moves three different rollback boundaries behind one name and
  loses that; this is #152's wiring class.

## 2026-11-30 — duplicate-block and duplicate-expression: four real copies, the rest named classes

The 37 findings (23 `duplicate-block`, 14 `duplicate-expression`) were read
against the rule's own permission — "if these are intentional twins (parallel
structure), leave" — and against #152's list.

**Fixed (4 findings, 3 shapes):**

- **`loft/records/records.py` — the flag checks ask one question.** A clarification, a
  reflection and evidence each had to name what they attest (`people or items`,
  `people or places`, the three), spelled out as `raw.get(a) or raw.get(b)`.
  `names_something(raw, *, groups=(...))` is that question, and the item's three
  checks call it (the groups are keywords: a swapped pair of group names would
  be a silent bug the rule then caught).
- **`loft/records/records.py` — `sensitive`/`identified`.** Two identical
  "absent-or-boolean" blocks became `RecordField(raw, key).boolean()`, the field
  reader extended by the check both fields need.
- **`loft/live/item_row/item_projection.py`** — three optional columns were
  copied one by one before a loop that did the same for four more; all seven are
  the loop's list.
- **`loft/archive/archive.py`** — the record-under-review read branched person/place to
  fetch a table and call `record()`; `refs_key` was already computed, so one
  branch does it (the `isinstance` says which tables have the lookup, and `None`
  is the missing table).

**Judged and left (the classes #152 names):**

- **kind dispatch** — `_ref_name` (export.py:203) and the two bounds checks in
  the pages route (server.py:993): four and two branches over different
  collections/messages; each branch is the *thing* it names.
- **parallel loops over different record types** — the identity loops
  (identities.py:116, import_identity.py:141) and the mention loops
  (server.py:1269): people and places have their own refs and record types.
- **constructor wiring** — store.py:54, archive.py:202.
- **registration tables** — cli.py:263, cli.py:714.
- **the symmetric missing/unexpected pair** — import_pipeline.py:380.
- **optional-field and guard pairs** — dated_fact.py:71/91, journal_event.py:28,
  layout_line.py:104, http_headers.py:39, memory.py:730, schema.py:84,
  operational_backup.py:101, check_review_posted.py:555, sync.py:172: each is
  the same shape over a *different* field or table, and the rule's own message
  says to leave intentional twins.
- **records.py:1215** — the three flag checks are now one question but keep
  three different messages and groups; a table over them would add three fields
  to `ItemFlag` to remove three lines.

The `duplicate-expression` family is the same judgement at expression scale:
`mine`/`theirs` at mark.py:156–157, the mirrored crop windows in the research
renderers, and the same comprehension shape over different data.

## 2026-11-30 — the suppression audit: every marker read against its code

229 suppression sites (210 per-site markers, 19 `ignore-file`) and the config's
four global ignores and 37 path sections, read against the code. The judgement
is recorded here; `.lucidlint.toml` carries the one-line reasons.

### Counts

| | before | after |
|---|---|---|
| per-site markers | 210 | 209 |
| `ignore-file` | 19 | 19 |
| record-shape markers | 158 | 158 |
| gate warnings (warn) | 192 | 191 |
| failing actions | 0 | 0 |

Two dead per-site markers were removed and one archive long-param-list marker
was added for `decide_identification`'s signature, so the marker count moves
210 → 209. The one net warning is the dead `CacheFile` module. Record-shape stays at 158: a wire stays a `dict` and the record class names
it, or the marker stays with a why that names the wire. The one container that
became a record is `ContentVersion` (below).

### Dead markers — removed (they suppressed nothing)

- **`loft/app/api/server.py` closures** at the old `_drop_from_projection`
  line. It sat at module level, above an unrelated function, and the module's
  `closures` config entry carries the policy. Removing it produced no finding.
- **`tools/review.py` long-param-list** above `class Investigation`. The class
  has no constructor; the live marker is the one above `investigate`.
  Removing it produced no finding.

Both are invisible to `stale-suppression` because the marker is not attached to
a line the rule reports. The audit found them by removing each marker and
re-scanning.

### Whys corrected to name the current code

- **The counts reports** in `export.py` (`verify`, `_write_identities`, the
  manifest and its counts), `import_pipeline.py` (`BatchPlan.counts`),
  `import_reviews.py` (`PlannedReview.counts`), `import_items.py` (`_counts`)
  and `verification.py` (`_expected_counts`) now name the report and what
  compares it, not a table's columns.
- **`loft/live/people/people.py`** now cites TECHSPEC/08 §19.6 (a repository on
  `Change`), the statement the two halves implement.
- **`loft/pipeline/sync.py`** names the `(batch_id, page)` pair the five page
  functions pass together, the 40-call-site seam, and `PageRef` as its own
  refactor; `document_readiness` names the boundary's page order.
- **`loft/pipeline/chain.py`** names the test-seam wrapper and its six test callers.
- **`loft/pipeline/model/vlm.py`** says the variant ladder records each failure and
  re-raises the last when every rung fails.
- **The broad-except class** is `auth.py` ×3, `walk_review.py` and `vlm.py` ×2.

### Fixed in code (marker removed or narrowed)

- **`loft/archive/compat_items.py` `_content_files`** returned
  `list[tuple[str, str]]`; it now returns the exporter's own
  `ContentVersion(filename, sha)` NamedTuple. The marker that covered the
  return is gone; the `contents` map stays a dict with a marker, because it is
  the item event's content map, not a record.
- **Dead code the config ignores hid:** `loft/pipeline/model/cache_file.py`
  (`CacheFile`) — no reference anywhere; `loft/pipeline/model/vlm.py`
  `line_orientation_degrees`, `ANGLE_PROMPT` and the now-unused `re` import;
  `loft/pipeline/box.py` `orientation_from_aspect` — dead after the layout refactor.
- **The attested-edge eval** carried a second copy of the production patterns
  and resolver, with fewer patterns, and its skip condition looked for
  `people.json` while the archive stores `people-N.json`, so it never ran. It
  now calls `tools.attestation.attested_edge_gaps` over `Person`/`Relationship`
  records and globs `people*.json`; `make verify` runs it against the live
  archive. The config's `unused` entry for `loft/archive/attestation.py` states why
  the production-only reference count cannot see that caller.
- **Config entries removed:** `tools/eval_review.py` (moved to
  `loft/evals/eval_review.py`), `loft/pipeline/detect/box.py` and
  `loft/pipeline/model/vlm_cache.py` (deleted modules),
  `loft/evals/spike_vlm_contract.py` (now a package), `loft/live/people.py`
  (now a package), and entries that hid zero findings: `loft/live/store.py`
  `partition`, `loft/evals/eval_band_size.py` `god-class`,
  `loft/evals/walk_review.py` `unused`, `loft/document/detect/mark.py` /
  `loft/document/rows/rows.py` / `loft/pipeline/transcribe/transcripts.py` /
  `loft/pipeline/chain.py` / `loft/archive/memory.py` / `loft/records/records.py` `unused`,
  `loft/archive/archive.py` `unused`/`god-class`/`long-param-list`,
  `loft/archive/gedcom_document.py` `god-class`/`long-param-list`,
  `loft/pipeline/detect/reader.py` `unused`/`god-class`, and `loft/live/pages.py`
  `feature-envy`. The one-off archive/page cases keep their per-site why.
  `[loft/archive/archive.py]` and `[loft/archive/gedcom_document.py]` now ignore only
  `partition`; `[loft/pipeline/detect/reader.py]` only `partition`.
- **The `class-module` global ignore** stays: its message displays as
  `standard` (#160), so the census is the only place its 20 findings are
  visible; the domain-noun file names are the standards' stated exception.

### Kept, each why checked (the class verdicts)

- **broad-except (6)**: `auth.py` ×3 (the callback's no-500 boundary, the
  device grant's re-raise, the token verification's honest `None`),
  `walk_review.py` (a CLI per-page boundary that reports and skips),
  `vlm.py` ×2 (the variant ladder; the module's `VlmError` contract).
- **monkeypatch (15)**: the auth env seams (the test's subject is the missing
  or configured client), `LOFT_LOCALE` (the locale-aware parser's env),
  `Schema.TRUTH` (the schema path under test), and `conftest`'s socket guard.
- **loop-pipeline (5)**: `_compare`'s three gathers build no collection;
  `chain.py` calls a model per iteration; `mark.py` is a per-column maximum.
- **latent-class (3)**: `People` (the §19.6 repository); `sync.py`'s
  `(batch_id, page)` pair (`PageRef` its own PR); the research report (one flat
  body, one fixture).
- **long-param-list (11)**: the archive's document identity and determination,
  the GEDCOM per-person call, the VLM call's one required argument + defaults,
  the DI-seam constructors/helpers, and the investigation.
- **inline-import (3)**, **unused (2 test seams)**, **swallow (2 terminal
  boundaries)**, **partition (1 retry policy)**, **magic-number (1 regex
  group)**, **feature-envy (1 page transaction)**, **closures (1 config
  entry)**, **fakefs (19 `ignore-file` + 1)**: unchanged, each naming the
  current seam.

### Policy

- **record-shape: per-site, no config ignore.** A new violation in new code
  has no marker and fires. The residual is the tool's #143 gap (a boundary
  caller returning `X.to_dict()`, the wire-alias literal, the publication
  literal, the list-of-wire return, the collection around a wire map); #143
  carries the shapes and counts. `bulk-suppression` is the tool counting the
  per-site judgements.
- **A container type is not a substitute for a class.** A wire stays a `dict`
  and the record class names it, or the marker stays with a why. The one
  container change in this tranche is `ContentVersion`, a class.
- **magic-number** retained (179 production literals: measurement/protocol
  values); **vague-name**, **duplicate-module** and **class-module** retained
  with the counts above.

## 2026-11-30 — the record shapes: the human archive's publication

The archive publication was the largest `record-shape` concentration (20
markers) and the one the `bulk-suppression` warning named. The schemas were
rebuilt in `_item_json`, `_refs`, `_asset_refs`, the identity tables, the
manifest and the counts. They are now records, one per concept, in
`loft/live/export/`:

- `ItemJson` (`ItemJson.to_dict`) — the item's identity, references, assets and
  content, with `ContentEntry`/`ViewerExtra` for the two dynamic parts.
- `RefJson`/`RefBasis` — one reference and its basis; `RefKind` is the
  kind → collection/label table.
- `AssetJson` — one item asset; `ManifestAsset` — the manifest's asset row.
- `Manifest`/`ManifestPage` — the published manifest.
- `Counts` — the eight counts the export writes and verifies; `verify` compares
  the same record the manifest publishes.
- `IdentityExport`/`TableJson` — the identity tables' records and their
  top-level wire; `JsonDocument` is the serializer's protocol.
- `DateTree`/`date_text` moved beside the publication.

The package also follows the repo's one-class-per-file rule. `HumanArchive`
now composes the records; `_write_json` takes a `JsonDocument`, so the
serializer has no bare-dict parameter. The export's `record-shape` findings are
zero, and the tests read `report.counts.items` instead of
`report.counts["items"]`. Across this tranche: record-shape markers
158 → 119, per-site markers 209 → 170, gate warnings 192 → 187. The
fixtures are typed too: `HouseFiction` holds `Person`/`Place`/`Relationship`
records, and the eval fixtures build the projection wire with
`Person(...).to_dict()` — the test still parses the wire, and the data is
checked by the record's constructor.

The remaining 119 markers split. The next tranches are the API answer returns
(`server.py` has the answer classes but returns bare dicts), the event payload
decoders (the `BatchPayload`/`DocumentPayload`/`SessionWire`/`PagePayload`
classes exist but the decoders rebuild the envelope), and the reading/tint/
basis seams (`ReadingState`/`RowTint`/`DecisionBasis` exist but their dicts
cross internal functions). The rest are the cases where a type is the wrong
tool: a wire literal that is already the argument to a record's `from_dict`
(the row decoders), a vocabulary table, and an external API/alias wire. Filed upstream as #163 with
those repros. The message for a `to_dict()` boundary caller ("the shape has no
name") is false when the call site names the record; filed as #164.

## 2026-11-30 — the route answers name their shape

The 10 `record-shape` markers in `loft/app/api/server.py` read against the
code. The trigger is the **signature**, not the body: a route annotated
`-> dict[str, Any]` (or a union with it) whose value is an answer record's
wire. A reduced probe on 0.10.0 confirms it — `def f() -> dict[str, Any]:
return Answer().to_dict()` fires; the same body annotated `-> Answer` (or
`-> Any`) does not. That is what #164 got wrong when it claimed the internal
`to_dict()` was the defect: it was closed/retracted, and the fix is the call
site's type.

Eight routes now return their answer record, or the response that writes its
`to_dict` at the HTTP boundary:

- `login` → `LoginAnswer`; `me` → `MeAnswer`; `device_start` →
  `DeviceStartAnswer`; `device_poll` → `DevicePollReply`; `assess` →
  `AssessAnswer`; `delete` and `review_message` → `OkAnswer`; `review_text`
  → `ReviewTextAnswer` (already field-for-field its wire).
- `AnswerResponse` (new, with the `AnswerWire` protocol) writes a record's
  `to_dict` at the boundary. It is used where the wire omits a field the
  class still holds (`LoginAnswer` omits `detail` on success;
  `DeviceStartAnswer` omits `detail`; `MeAnswer`'s `authenticated` is derived
  from the session user; the device poll's `ok`/`complete` envelope is not
  the grant's own record). Returning the dataclass directly would serialise
  its fields with `dataclasses.asdict` and change those wires.
- New records: `AssessAnswer` (the assessment under `ok`), `OkAnswer` (the
  bare acknowledgement), `DevicePollReply` (`{ok, complete}` or the grant's
  answer under `ok`). `DevicePollAnswer` itself keeps its marker: its
  `id_info` is the wire name of the session user, the alias class in #143.

Two are boundary shapes, not unnamed records, and keep their marker:

- `read_projection` returns one published projection file's **entry list**
  (each entry is a `Person`/`Place`/`Theme`/`Item` wire the same file
  publishes); `Knowledge.from_projection` is the one conversion point and
  names the record each entry becomes. The list around the wires has no
  record of its own (#143's list-of-wire shape).
- `projection_document` serves one published projection file whole; the
  exporter that writes it owns the document (`loft/live/export/`), and the
  server is the boundary that hands it to the browser (#143).

The route wires are pinned by `tests/pipeline/test_answer_records.py`
(`OkAnswer`, `AssessAnswer`, `DevicePollReply` and `AnswerResponse`); the
existing `review/text` and `delete` tests assert their key sets unchanged.

| | before | after |
|---|---|---|
| record-shape markers | 119 | 111 |
| gate warnings (warn) | 187 | 187 |
| failing actions | 0 | 0 |

#164 is closed/retracted and is no longer cited as live. The remaining
false-positive classes stay in **#163** (the `_row`/`from_row` wire that is
immediately a record's `from_dict` argument, vocabulary tables, the external
API/alias wire).

## 2026-11-30 — the event payloads decode themselves

The six decoder markers in the live store's replay path: the payload classes
(`BatchPayload`, `DocumentPayload`, `SessionPayload`, `PagePayload`,
`ItemPayload`) owned the *encode* (`to_dict`) while a free function rebuilt the
same envelope from a raw dict on the *decode* side. The trigger here is the
decoder's `payload: dict[str, Any]` parameter, whose value is a fixed-shape
event payload (a probe on 0.10.0: the free function fires; a classmethod
`X.from_dict` returning `X` does not — the class names the result).

Each payload now owns both directions:

- `BatchPayload.from_dict` decodes the batch and its scans. `BatchBundle` held
  the identical pair and is gone: the projection's write takes `BatchPayload`,
  and `Batches.save` builds it (`ContentVersion`'s consolidation, § the
  suppression audit).
- `DocumentPayload.from_dict` decodes the document and page order;
  `DocumentPayload.bundle(version)` makes the projection's `DocumentBundle`
  (the pages gain their ordinals there).
- `SessionPayload.from_dict` decodes the session wire and its thinking map.
- `PagePayload.from_dict` decodes the page, reading and correction;
  `PagePayload.bundle(content, version)` re-derives the rows from the reading
  blob — the one source — and builds `PageBundle`.
- `ItemPayload.from_dict` decodes the sidecar, its content by kind and its
  asset catalog; the two `payload_*` helpers are gone (the fields are typed on
  the record).

`LiveStore.rebuild_*` now calls `Payload.from_dict(json.loads(event["payload"]))`,
so the event table's JSON text is the only raw wire left at that seam. The
reading-blob/save/`_bytes` markers in `pages.py` stay for the reading tranche:
those are the reading artefact's body and the event's encrypted-at-rest body,
not a payload envelope.

| | before | after |
|---|---|---|
| record-shape markers | 111 | 105 |
| gate warnings (warn) | 187 | 187 |
| failing actions | 0 | 0 |

## 2026-11-30 — the tint, basis and reading seams

The internal seams that passed records as dicts, read against their callers.

- **The tints.** `row_tints` returns `list[RowTint]`; `RowCorrection.tints`,
  `RowAdjustmentsAnswer.tints` and `PageReviewState.tints` hold the records.
  `draft_payloads` and `RowAdjustmentsAnswer.to_dict` serialise them at their
  own wires — the drafts JSON and the row-adjustments answer are unchanged.
- **The basis.** `DecisionBasis` is decoded at the two boundaries that hold
  it (the review row's old decision and the identify-decide route), so
  `decision_disposition`, `_with_basis` and `receipt` take the record.
  `MappedBasis` is the live review row's basis record: the assigned
  basis/confidence beside the reviewer's words, with `to_dict` omitting a
  field the decision did not state (the row's basis column keeps its wire).
  `DecisionBases` now holds two `MappedBasis` values, not dicts.
- **The import reading.** `WorkPage.reading` returns `RowsReading` and
  `rotation`/`_revision` read it; `words` returns `tuple[Word, ...]`. The
  persisted full-reading blob stays the boundary: `reading_blob` composes
  the record and the detector's words into the content JSON, and
  `reading_rows` reads that blob back. `RowsReading` has no `words` field —
  the blob is the reading plus the detector's list — so a `ReadingBlob`
  class would duplicate the record to add one field; the two functions name
  the blob wire instead.

### Judged, left (each why names the current wire)

- **The counts reports** (`import_items._counts`, `BatchPlan.counts`,
  `PlannedReview.counts`, `verification._expected_counts`, and the reports'
  `counts` fields) are CLI output, not persisted: `loft/cli/cli.py` sorts and
  prints them, and the import reports have different key sets. The standard's
  "don't let output format drive the domain model" applies. The export's
  `Counts` is a record because it is persisted in the manifest and verified
  against it — the contrast, not an inconsistency.
- **`classify.json`'s map** is the wire. Decoding it to
  `PageClassification` at the import boundary was tried and rejected 22
  tests: archived entries predate `confidences`, so the record's invariant
  would refuse batches the import must still read. The `plan` marker names
  that compatibility; `classify_pages` still returns the records on the write
  side, and the map's value type names each entry (#163).
- **The item import's normalised sidecar** (`_dedupe`, `_normal`) is the
  item wire immediately handed to `Item.from_dict` (or compared as the
  projection's own wire); the record validates the result, and a third
  representation would be the row class again (#163).
- **The row decode tables** (`_row`, `from_row`, the identity readers, the
  legacy compat tables) build a record's `from_dict` argument; the record
  names the result (#163).
- **The vocabulary tables** (`ItemImport.CONTENT_KINDS`, `RowTint.FIELDS`,
  the page-kind tables, the PII markers) are key→value vocabularies, not
  fields; a class would be the table with a new name.
- **The external wires**: the model request/answer envelopes
  (`orientation_report`, `reasoning`, `image_content`, `identifier`), the
  Google client config, the event-row columns and the projection documents.
  The class that owns each wire either exists at the boundary or the wire is
  the external contract (#143/#163).
- **The page→value maps** (`score_boundaries`/`GroupingScorer` dims and
  flags, `Mark.by_parent`, the GEDCOM `by_id`, `classify_pages`) name their
  value type in the annotation. A collection class would be the same
  dictionary with a new name; the standards' "a group that travels together"
  starts when the map itself has a role (these are per-page lookups, not a
  record) (§2.2, #163).
- **The document wires and aliases**: the polygon's corner wire (`trace`),
  the drawn-lines fixture (`RowAdjustments`), the transcript's kind→type /
  text→transcript renames, the `date_json`/`from` keyword, the tint's stated-
  fields check, and `DevicePollAnswer`'s `id_info`. The record owns the wire
  and the alias is the contract; a field cannot spell a Python keyword, and
  renaming the stored key is a schema change (#143).
- **The sync contract wires**: `ConfirmationPayload.validate`/
  `_check_agreement`/`Outbox.add` receive the frontend's confirmation JSON
  (validated before it is recorded), `draft_payloads` returns the composed
  drafts the review surface reads, and the rotate journal's `from` is the
  keyword alias (#143).
- **The archive's sidecar/identity wires**: `loft/archive/archive.py`'s item
  sidecars and `loft/records/records.py`'s identity basis/tombstone literals are
  passed to `Item.from_dict`/the identity validators, which name the result;
  the item event's content map is keyed by content kind (#163).
- **The operational backup's row wires** (`vocabulary.json`,
  `db-manifest.json`) are the backup's external document shape, read back by
  a restore; a class would be a second copy of the table's columns.
- **The research spikes' fixture literals** are data for a rendered
  experiment, not a record the code reads back.
- **The remaining row/legacy tables** (`identity/*._row`, `from_row`,
  `item_row`, `compat/*`, `compat_items`, `compat_pages`) are the table's
  column wire handed to a record's `from_dict`, or the frozen compatibility
  format; a third representation would be the row class again (#163).

| | before | after |
|---|---|---|
| record-shape markers | 105 | 96 |
| gate warnings (warn) | 187 | 187 |
| failing actions | 0 | 0 |

## 2026-12-01 — the reading blob is the `RowsReading` record

Supersedes the 2026-11-30 judgement that left the persisted full-reading blob
as a boundary wire. The reading is one persisted record; the live blob is the
same record with the detector's words attached, which TECHSPEC §16.16 already
calls `RowsReading`. Leaving it a dict meant the class could not author the
thing the store persists, the import built the blob twice, and five readers
re-parsed the same keys.

- `RowsReading` now carries `words: tuple[Word, ...]`; `from_dict` reads the
  work `rows.json` (no words) and the live blob (with words), and `to_dict`
  writes `words` only when present. `for_page` sets the target page, applied
  rotation and revision.
- `reading_blob.py` is gone; `Pages.save` takes a `RowsReading`,
  `Pages.reading_blob` returns one, `reading_rows` takes one, and
  `PagePayload.bundle` decodes the content blob into one. `PagePlan.reading`
  is the record; `BatchPlan.counts`, `_expected_rows` and `_compare_page` read
  its fields. The import builds the blob once, not twice.
- The compatibility export reads the record (`adjusted_rows(reading, drawn)`),
  and `PageCompatibility` writes `RowsReading.to_dict()` at the old table's
  boundary.
- `_compare_page` compares the reading **wires** (`to_dict()`), not the
  records: `Word` is identity-equal (it has no `__eq__`), so two decodes of the
  same word wire are not equal. That is the import's verification boundary; a
  record comparison would need word equality first.
- Old blobs still decode (`words` absent → empty tuple). New blobs omit an
  empty `corrected`/`words` key; they are content-addressed, so the old blobs
  stay readable and verifiable and no data migration is required. Re-importing
  or a `loft` migration can rewrite the archive's blobs in the canonical form
  if byte-level uniformity is wanted.

The reading cluster's remaining markers name the two shapes that are not the
reading: `_bytes` is the event body's JSON wrapper, and `ReadingState.to_dict`
is the event/column alias (`sha256`/`corrected` vs `reading_sha`/`corrected_sha`,
#143).

| | before | after |
|---|---|---|
| record-shape markers | 96 | 89 |
| gate warnings (warn) | 187 | 186 |
| failing actions | 0 | 0 |
