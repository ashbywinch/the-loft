# The flip runbook — the database becomes the read source

Status: **for B7-ii; not run.** The switch is `LOFT_READ_DB` (unset: the file
tree; `1`/`true`/`yes`: the live database). This is the operator's order for
the flip, the walk, the freeze and the rollback. The equality the flip rests on
is proven by `loft parity` on the real archive (B7-i).

## Before the flip

1. **Parity green.** `make verify` on the real archive: the published JSON and
   the asset tree derived from the database must equal the file archive's. A
   single differing file stops the flip.
2. **A verified backup.** `loft backup` (the operational backup), and the
   nightly dump's marker — the flip is not the day to discover a missing copy.
3. **The baseline walk.** Walk the app on the file tree once
   (`docs/review-surface.md`): Home, Timeline, an item lens, a person page,
   search, the review hub, the row surface, the import chat. Note anything
   already wrong, so the after-walk judges the flip, not the app.
4. **Quiesce the writer.** Stop `loft work` for the window. The service is the
   only writer; a paused worker leaves no stage mid-run.

## The flip

1. Set `LOFT_READ_DB=1` in the supervised server's environment and restart
   `loft serve`. The server now publishes from the database after every write,
   and its read routes serve that projection.
2. `loft publish` once by hand (it reads the database with the flag on) and
   confirm `app/data` is the projection the parity gate proved. A publish
   from the database is the same files.
3. **Walk the app again**, on the database-built projection. The walk's
   checklist is the acceptance; a difference is a parity gap that the diff did
   not see (a route, not a file) and rolls the flip back.
4. **Freeze the old-shape archive tree.** With the flag on, the service's
   identity, item and review exporters are unbound, so nothing rewrites the
   tree; make it read-only (`chmod -R a-w <archive>`) so a stray writer fails
   loudly. The tree is now the rollback's snapshot, at its pre-flip state.
   The **work tree stays writable**: the pipeline's page/classify/document
   exporters write it until B8.
5. Resume `loft work`. The pipeline stages keep writing through the service,
   and their work files continue to be exported.

## The rollback

The rollback is the flag, and it costs the writes made after the flip in the
old-shape tree (the database has them; the new human archive can be exported
with `loft export`):

1. Stop the server.
2. Unset `LOFT_READ_DB`; restart. The service reads and publishes the file tree
   again — the frozen snapshot.
3. `loft publish` to regenerate `app/data` from the snapshot.
4. Resume the worker.

If the flip's failure is in a route rather than the data, fix the route and
retry the flip; do not leave half the service on each source.

## What stays on files after the flip

- The **work tree** (`work/<batch>/...`): the pipeline's stages read and export
  it until B8; its compatibility exporters remain bound.
- The **direct reads** (printed pages and forms): their text stays a work file
  until those pages are read as rows.
- The **new human archive** is `loft export`'s output (A8), not the old-shape
  tree; the nightly export/backup is C4, not this flip.
