# The pipeline-in-DB measurements (C8)

**Status:** record — the 50k-page synthetic measurement behind C8 and spike 31.
**Date:** 2026-12-15.
**Plan:** `REWRITE-PLAN.md` row C8; `TECHSPEC/10-spikes.md` spike 31.

## Command

```bash
.venv/bin/python -m scripts.pipeline_db_measurement --pages 50000
```

The script (`scripts/pipeline_db_measurement.py`) builds a fresh deterministic
synthetic store in a temporary directory through the production write seam
(`AdoptWrites`, `PageWrites`, `OperationalBackup`). It never opens the real
archive, registry or volume, and the temporary directory is removed when it
ends. The result can be written with `--report <path>`; the profile can be
changed with `--batch-size`, `--lines` and `--words-per-line` (defaults: 100
pages per batch, 2 lines per page, 2 words per line).

The recorded run used `TMPDIR=/var/tmp` so the temporary store lived on the
workspace disk rather than a small tmpfs; that only changes the filesystem the
temporary directory is on.

## Measured result — 2026-12-15

Profile: **50,000 pages** in **500 batches** of 100 pages; each page has a
2-line × 2-word synthetic reading, unique per page. The reading shape is
compact; the DB and backup sizes scale with the reading blobs and rows stored
per page.

| Measure | Result |
|---|---|
| DB size | 221,167,616 bytes (210.92 MiB) after `wal_checkpoint(TRUNCATE)` |
| Rows | 50,000 pages, 50,000 content blobs, 100,000 `page_rows`, 100,500 events |
| Write time | adoption 19.299 s; 50,000 one-change page reads 268.625 s (5.372 ms/page); total 287.923 s |
| Backup size | 376,002,367 bytes (358.58 MiB) in 50,012 files, written in 31.536 s |
| Backup manifest | `exported_through` 100,500 |
| Lock-hold probe | backup file write held the writer's lock: **false**; source transaction open: **false** |

The write time is dominated by the per-page `Change` commits under the
canonical `synchronous=FULL` SQLite pragma on this machine; the pipeline runs
off the request path. The backup includes the SQL dump, the content files, the
event log, the manifests and the schemas, and its manifest's
`exported_through` matches the store's last event.

## Lock-hold proof

The deterministic suite `tests/live/test_lock_hold.py` pins the two slow-work
boundaries:

- a pipeline model call (`BatchRun.classify_pages` with a fake classifier)
  runs with no transaction open and `store.lock` not owned; the stage's
  `Change` is a separate short transaction;
- `OperationalBackup.write` snapshots the database to memory under the lock,
  then writes its files with the lock free — the probe inside the dump file
  write sees the lock unowned and no source transaction.

`OperationalBackup.write` is the one place that held the writer's lock across
file writes; it now copies the database to an in-memory SQLite snapshot under
`store.lock` and writes every backup file from that snapshot after releasing
the lock.
