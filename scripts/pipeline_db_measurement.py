"""C8 — the 50k-page synthetic measurement for the pipeline in the database.

Builds a deterministic temporary live store through the production write seam
(`AdoptWrites`, `PageWrites`, `OperationalBackup`) and reports the DB size, the
write time, the backup size and the backup's lock-hold probe. It never opens
the real archive, registry or volume: every path is a fresh temporary directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, override

from document.reading_line import ReadingLine
from document.word import Word
from loft.live.adopt_writes import AdoptWrites
from loft.live.operational import OperationalBackup
from loft.live.page_writes import PageWrites
from loft.live.store import LiveStore
from loft.live.tables import ContentTable, EventsTable, PageRowsTable, Tables
from pipeline.batch_record import BatchRecord
from pipeline.rows_reading import RowsReading


def _lock_held(lock: threading.RLock) -> bool:
    """Probe the lock via its public `acquire`: another thread's non-blocking
    attempt fails only while the current thread holds the lock."""
    done = threading.Event()
    outcome: list[bool] = []

    def attempt() -> None:
        acquired = lock.acquire(blocking=False)
        if acquired:
            lock.release()
        outcome.append(not acquired)
        done.set()

    thread = threading.Thread(target=attempt)
    thread.start()
    done.wait()
    thread.join()
    return outcome[0]


class _ProbingBackup(OperationalBackup):
    """The backup with a lock-hold probe around its dump file write."""

    def __init__(self, store: LiveStore, out: Path) -> None:
        super().__init__(store, out)
        self.lock_held: bool = True
        self.in_transaction: bool = True

    @override
    def _write_dump(self, connection: Any) -> None:
        self.lock_held = _lock_held(self.store.lock)
        self.in_transaction = bool(self.store.connection.in_transaction)
        super()._write_dump(connection)


class _SyntheticPages:
    """The deterministic page images, readings and batches for one measurement."""

    def __init__(self, *, pages: int, batch_size: int, lines: int, words_per_line: int) -> None:
        self.pages: int = pages
        self.batch_size: int = batch_size
        self.lines: int = lines
        self.words_per_line: int = words_per_line

    def batches(self, root: Path) -> list[BatchRecord]:
        records: list[BatchRecord] = []
        for start in range(0, self.pages, self.batch_size):
            index = len(records)
            batch_id = f"measure-{index:04d}"
            size = min(self.batch_size, self.pages - start)
            pages = {
                f"p{number:05d}.jpg": hashlib.sha256(f"page-{number}".encode()).hexdigest()
                for number in range(start, start + size)
            }
            records.append(
                BatchRecord(
                    batch_id=batch_id,
                    path=root / batch_id,
                    label=f"Measure batch {index}",
                    status="pending",
                    arrived_at=f"2026-01-01T{index // 3600 % 24:02d}:{index // 60 % 60:02d}:{index % 60:02d}+00:00",
                    pages=pages,
                    fingerprint=sorted(pages.values()),
                )
            )
        return records

    def reading(self, number: int, page: str) -> RowsReading:
        line_records: list[dict[str, Any]] = []
        words: list[Word] = []
        for line in range(self.lines):
            y0 = 120 + line * 180
            words_on_line = [f"w{word}" for word in range(self.words_per_line)]
            line_records.append(
                ReadingLine(
                    index=line,
                    text=f"page {number} line {line}: {' '.join(words_on_line)}",
                    box=[100, y0, 1500, y0 + 80],
                    orientation=0,
                    box_source="reader",
                    words=[],
                ).to_dict()
            )
            for word in range(self.words_per_line):
                x0 = 110 + word * 300 + (number % 13) * 3
                words.append(
                    Word(
                        x0,
                        y0 + 20 + (number % 5),
                        x0 + 120,
                        y0 + 70 + (number % 5),
                        line=line,
                        baseline=y0 + 70 + (number % 5),
                        waistline=y0 + 20 + (number % 5),
                    )
                )
        return RowsReading(
            page=page,
            width=1700,
            height=2200,
            rotation=0,
            revision=1,
            lines=line_records,
            words=tuple(words),
        )


def _directory_bytes(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


# lucidlint: ignore record-shape the measurement report's JSON wire
def _run(
    *,
    pages: int,
    batch_size: int,
    lines: int,
    words_per_line: int,
    workdir: Path,
) -> dict[str, Any]:
    synthetic = _SyntheticPages(pages=pages, batch_size=batch_size, lines=lines, words_per_line=words_per_line)
    database = workdir / "loft.db"
    store = LiveStore.create(database, app_version="measure")
    try:
        records = synthetic.batches(workdir / "scans")
        writes = AdoptWrites(store)
        started = time.perf_counter()
        for record in records:
            _ = writes.register(record)
        adopt_seconds = time.perf_counter() - started

        page_writes = PageWrites(store)
        started = time.perf_counter()
        number = 0
        for record in records:
            for page in sorted(record.pages):
                _ = page_writes.read(f"{record.batch_id}/{page}", synthetic.reading(number, page), actor="pipeline")
                number += 1
        read_seconds = time.perf_counter() - started
        store.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

        db_bytes = database.stat().st_size
        # lucidlint: ignore record-shape the measurement's counts report wire
        counts = {
            "events": EventsTable(store.connection).count(),
            "content": ContentTable(store.connection).count(),
            "page_rows": PageRowsTable(store.connection).count(),
            "pages": Tables.by_name("pages")(store.connection).count(),
        }

        backup_dir = workdir / "backup"
        started = time.perf_counter()
        probe = _ProbingBackup(store, backup_dir)
        report = probe.write()
        backup_seconds = time.perf_counter() - started
        backup_bytes = _directory_bytes(backup_dir)

        # lucidlint: ignore record-shape the measurement report wire (JSON output)
        return {
            # lucidlint: ignore record-shape the measurement's profile record
            "profile": {
                "pages": pages,
                "batches": len(records),
                "batch_size": batch_size,
                "lines_per_page": lines,
                "words_per_line": words_per_line,
            },
            # lucidlint: ignore record-shape the measurement's db record
            "db": {
                "bytes": db_bytes,
                "mb": round(db_bytes / (1024 * 1024), 2),
                "counts": counts,
            },
            # lucidlint: ignore record-shape the measurement's writes record
            "writes": {
                "adopt_seconds": round(adopt_seconds, 3),
                "read_seconds": round(read_seconds, 3),
                "read_ms_per_page": round(read_seconds * 1000 / pages, 3) if pages else 0.0,
                "total_seconds": round(adopt_seconds + read_seconds, 3),
            },
            # lucidlint: ignore record-shape the measurement's backup record
            "backup": {
                "bytes": backup_bytes,
                "mb": round(backup_bytes / (1024 * 1024), 2),
                "seconds": round(backup_seconds, 3),
                "files": len([item for item in backup_dir.rglob("*") if item.is_file()]),
                "exported_through": report.exported_through,
            },
            # lucidlint: ignore record-shape the measurement's lock-hold record
            "lock_hold": {
                "backup_file_write_lock_held": probe.lock_held,
                "backup_file_write_in_transaction": probe.in_transaction,
            },
        }
    finally:
        store.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Measure the pipeline-in-DB at a synthetic page count.")
    parser.add_argument("--pages", type=int, default=50_000)
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--lines", type=int, default=2)
    parser.add_argument("--words-per-line", type=int, default=2)
    parser.add_argument("--report", type=Path, default=None)
    arguments = parser.parse_args(argv)
    if arguments.pages <= 0 or arguments.batch_size <= 0 or arguments.lines <= 0 or arguments.words_per_line <= 0:
        parser.error("pages, batch-size, lines and words-per-line must be positive")
    with tempfile.TemporaryDirectory(prefix="loft-measure-") as directory:
        result = _run(
            pages=arguments.pages,
            batch_size=arguments.batch_size,
            lines=arguments.lines,
            words_per_line=arguments.words_per_line,
            workdir=Path(directory),
        )
    text = json.dumps(result, sort_keys=True, indent=1) + "\n"
    if arguments.report is not None:
        arguments.report.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
