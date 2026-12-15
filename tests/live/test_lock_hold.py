"""C8 — the write lock is never held across slow work.

Spike 31 and spike 6: no transaction holds the writer's lock across a model
call, a file write or a network hop. The tests check the live lock state from
inside the injected slow seam, deterministically (no sleeps, no clock).
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import override

from loft.live.adopt_writes import AdoptWrites
from loft.live.operational import OperationalBackup
from loft.live.stage_writes import StageWrites
from loft.live.store import LiveStore
from pipeline.batch_record import BatchRecord
from pipeline.chain import BatchRun
from pipeline.page_classification import PageClassification
from tools.records import Person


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


def test_the_change_lock_is_released_when_a_model_call_runs(tmp_path: Path) -> None:
    """The pipeline's model seam runs with no transaction and the writer's
    lock free; the stage's change is a separate, short transaction."""
    live = LiveStore.in_memory(app_version="test")
    try:
        folder = tmp_path / "pile"
        folder.mkdir()
        for name in ("p1.jpg", "p2.jpg"):
            _ = (folder / name).write_bytes(b"not read by the classifier stub")
        record = BatchRecord(
            batch_id="adopt-0001",
            path=folder,
            status="pending",
            arrived_at="2026-12-03T10:00:00+00:00",
            pages={"p1.jpg": "hash-1", "p2.jpg": "hash-2"},
            fingerprint=["hash-1", "hash-2"],
        )
        _ = AdoptWrites(live).register(record)
        registry = tmp_path / "registry"
        registry.mkdir()
        _ = (registry / "adopt-0001.json").write_text(json.dumps(record.to_dict()), encoding="utf-8")
        stages = StageWrites(live, tmp_path / "work", registry)
        seen: list[tuple[bool, bool]] = []

        def classifier(_page: Path) -> PageClassification:
            seen.append((_lock_held(live.lock), live.connection.in_transaction))
            return PageClassification("handwriting")

        run = BatchRun(
            "adopt-0001",
            work_dir=tmp_path / "work",
            registry_dir=registry,
            stages=stages,
            classifier=classifier,
        )
        with live.change(actor="test"):
            assert _lock_held(live.lock), "a Change holds the writer's lock"
        assert not _lock_held(live.lock)

        _ = run.classify_pages([folder / "p1.jpg", folder / "p2.jpg"])

        assert seen == [(False, False), (False, False)]
        assert not _lock_held(live.lock)
        staged = live.pages.get("adopt-0001/p1.jpg")
        assert staged is not None and staged.category == "handwriting"
    finally:
        live.close()


def test_the_write_lock_is_not_held_across_a_backup_file_write(tmp_path: Path) -> None:
    """The operational backup snapshots the database under the lock, then
    writes its files with the lock free."""
    live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    try:
        with live.change(actor="import") as change:
            _ = change.people.save(Person.from_dict({"id": "p-aria", "name": "Aria Barlow"}))
        observed: list[tuple[bool, bool]] = []

        class _ProbingBackup(OperationalBackup):
            @override
            def _write_dump(self, connection: sqlite3.Connection) -> None:
                observed.append((_lock_held(self.store.lock), self.store.connection.in_transaction))
                super()._write_dump(connection)

        out = tmp_path / "backup"
        report = _ProbingBackup(live, out).write()

        assert observed == [(False, False)]
        assert report.counts["people"] == 1
        assert OperationalBackup(live, out).verify().ok
    finally:
        live.close()
