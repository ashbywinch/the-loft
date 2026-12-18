"""B6a-i — adoption's batch, scans and pages write through the service.

The ported adoption scenarios: a new pile is one `Change` (the batch row, one
scan row per page, one page row per page), a re-run is a no-op, a pile whose
bytes changed supersedes the batch and resets only the pages whose sha changed,
and the startup sync replays every registry record the database lacks. The
suite runs on both stores (TECHSPEC/08 §19.7).
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from loft.live.adopt_writes import AdoptWrites
from loft.live.store import LiveStore
from loft.records.batch_record import BatchRecord

BATCH = "adopt-0001"
PAGES = {"p1.jpg": "hash-1", "p2.jpg": "hash-2"}


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _record(**overrides: Any) -> BatchRecord:
    values: dict[str, Any] = {
        "batch_id": BATCH,
        "path": Path("/scans/pile"),
        "label": "Box 1",
        "source": "external",
        "arrived_at": "2026-12-03T10:00:00+00:00",
        "pages": dict(PAGES),
        "fingerprint": sorted(PAGES.values()),
    }
    values.update(overrides)
    return BatchRecord(**values)


def _page_id(page: str) -> str:
    return f"{BATCH}/{page}"


def test_register_writes_the_batch_its_scans_and_its_pages(store: Any) -> None:
    assert AdoptWrites(store).register(_record()) is True

    batch = store.batches.get(BATCH)
    assert batch is not None
    assert (batch.label, batch.path, batch.status) == ("Box 1", "/scans/pile", "pending")
    assert batch.fingerprint == ["hash-1", "hash-2"]

    scans = store.batches.scans(BATCH)
    assert [scan.scan_id for scan in scans] == [_page_id("p1.jpg"), _page_id("p2.jpg")]
    assert [scan.ordinal for scan in scans] == [0, 1]
    assert [scan.sha256 for scan in scans] == ["hash-1", "hash-2"]

    page = store.pages.get(_page_id("p1.jpg"))
    assert page is not None
    assert (page.sha256, page.rotation, page.category, page.status, page.revision) == (
        "hash-1",
        0,
        "",
        "new",
        1,
    )
    assert len(store.events_for(BATCH, entity_kind="batch")) == 1


def test_a_second_register_is_a_no_op(store: Any) -> None:
    writes = AdoptWrites(store)
    assert writes.register(_record()) is True
    assert writes.register(_record()) is False
    assert len(store.events_for(BATCH, entity_kind="batch")) == 1
    page = store.pages.get(_page_id("p1.jpg"))
    assert page is not None and page.revision == 1


def test_a_changed_page_resets_only_the_page_whose_bytes_changed(store: Any) -> None:
    writes = AdoptWrites(store)
    _ = writes.register(_record())
    with store.change(actor="read") as change:
        page = change.pages.require(_page_id("p2.jpg"))
        _ = change.pages.save(replace(page, status="rows_pending", category="handwriting"), base=page.revision)

    changed = _record(pages={"p1.jpg": "hash-9", "p2.jpg": "hash-2"}, fingerprint=["hash-2", "hash-9"])
    assert writes.register(changed) is True

    reset = store.pages.get(_page_id("p1.jpg"))
    assert reset is not None
    assert (reset.sha256, reset.status, reset.category, reset.rotation) == ("hash-9", "new", "", 0)
    untouched = store.pages.get(_page_id("p2.jpg"))
    assert untouched is not None
    assert (untouched.sha256, untouched.status, untouched.category, untouched.revision) == (
        "hash-2",
        "rows_pending",
        "handwriting",
        2,
    )
    assert store.batches.scans(BATCH)[0].sha256 == "hash-9"


def test_sync_catches_up_every_registry_record(store: Any, tmp_path: Path) -> None:
    registry = tmp_path / "registry"
    registry.mkdir()
    for batch_id in (BATCH, "adopt-0002"):
        record = _record(batch_id=batch_id).to_dict()
        _ = (registry / f"{batch_id}.json").write_text(json.dumps(record), encoding="utf-8")

    writes = AdoptWrites(store)
    assert writes.sync(registry) == (BATCH, "adopt-0002")
    assert writes.sync(registry) == ()
    assert store.batches.get(BATCH) is not None
    assert store.pages.get(f"{BATCH}/p1.jpg") is not None
    assert store.pages.get("adopt-0002/p2.jpg") is not None
