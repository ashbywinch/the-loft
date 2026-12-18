"""C4 — the nightly job: content-addressed export and backup, retention, drill.

The suite pins the part the retention question turned on: an unchanged archive
does not create a new backup or a new monthly because the clock moved. The
identity is the event log, the content shas and the schema.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from loft.archive.operational import Continuity, LastVerifiedExport, NightlyJob, write_continuity
from loft.live.items import ContentInput
from loft.live.store import LiveStore
from loft.records.loft_paths import LoftPaths
from loft.records.records import Item, Person


def _store(tmp_path: Path) -> LiveStore:
    return LiveStore.create(tmp_path / "loft.db", app_version="test")


def _paths(tmp_path: Path) -> LoftPaths:
    return LoftPaths(
        scan_area=tmp_path / "scans",
        registry_dir=tmp_path / "registry",
        work_dir=tmp_path / "work",
        archive_dir=tmp_path / "old-archive",
        human_archive_dir=tmp_path / "human",
        backup_dir=tmp_path / "backup",
        nightly_staging=tmp_path / ".nightly",
    )


def _item(item_id: str, title: str, story: str) -> tuple[Item, tuple[ContentInput, ...], dict[str, bytes]]:
    raw = {
        "id": item_id,
        "type": "story",
        "title": title,
        "date": "1960",
        "date_precision": "year",
        "status": "catalogued",
        "people": [],
        "places": [],
        "themes": [],
        "assets": [{"kind": "story", "file": "story.txt", "caption": "The story, verbatim"}],
    }
    return (
        Item.from_dict(raw),
        (ContentInput(kind="story", data=story.encode("utf-8"), trust="confirmed"),),
        {"story.txt": story.encode("utf-8")},
    )


def _save_item(store: LiveStore, item: Item, content: tuple[ContentInput, ...], files: dict[str, bytes]) -> None:
    with store.change(actor="import") as change:
        _ = change.items.save(item, content=content, files=files)


def _seed(store: LiveStore) -> None:
    with store.change(actor="import") as change:
        _ = change.people.save(Person.from_dict({"id": "p-aria", "name": "Aria Barlow", "bio": "Wrote letters."}))
    _save_item(store, *_item("story-1", "The clock shop", "We visited Mallowfield."))


def _run(tmp_path: Path, store: LiveStore, when: datetime) -> Any:
    return NightlyJob(store, _paths(tmp_path), now=lambda: when).run()


def _manifest(path: Path) -> dict[str, Any]:
    return json.loads((path / "manifest.json").read_text(encoding="utf-8"))


def _db_manifest(path: Path) -> dict[str, Any]:
    return json.loads((path / "db-manifest.json").read_text(encoding="utf-8"))


def _files(path: Path) -> dict[str, str]:
    return {
        file.relative_to(path).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()
        for file in path.rglob("*")
        if file.is_file()
    }


def test_the_first_run_writes_the_archive_backup_monthly_and_marker(tmp_path: Path) -> None:
    store = _store(tmp_path)
    try:
        _seed(store)
        now = datetime(2026, 12, 6, 2, 0, tzinfo=UTC)
        report = _run(tmp_path, store, now)

        assert report.human_written and report.backup_written
        human = tmp_path / "human"
        nightly = tmp_path / "backup" / "nightly" / "2026-12-06"
        monthly = tmp_path / "backup" / "monthly" / "2026-12"
        assert _manifest(human)["content_id"] == report.content_id
        assert _db_manifest(nightly)["content_id"] == report.content_id
        assert monthly.is_dir() and _db_manifest(monthly)["content_id"] == report.content_id
        assert LastVerifiedExport.read(store.connection) == LastVerifiedExport(
            exported_through=report.exported_through, at=now.isoformat()
        )
        assert Continuity.read(store.connection).to_dict(now)["missed_nights"] == 0
    finally:
        store.close()


def test_an_unchanged_run_writes_no_file_and_creates_no_backup(tmp_path: Path) -> None:
    store = _store(tmp_path)
    try:
        _seed(store)
        first = _run(tmp_path, store, datetime(2026, 12, 6, 2, 0, tzinfo=UTC))
        human = _files(tmp_path / "human")
        nightly = _files(tmp_path / "backup" / "nightly" / "2026-12-06")
        monthly = _files(tmp_path / "backup" / "monthly" / "2026-12")

        second = _run(tmp_path, store, datetime(2026, 12, 6, 9, 0, tzinfo=UTC))

        assert not second.human_written
        assert not second.backup_written
        assert not second.changed
        assert _files(tmp_path / "human") == human
        assert _files(tmp_path / "backup" / "nightly" / "2026-12-06") == nightly
        assert _files(tmp_path / "backup" / "monthly" / "2026-12") == monthly
        assert len(second.retained_nightly) == 1
        assert len(second.retained_monthly) == 1
        assert first.content_id == second.content_id
    finally:
        store.close()


def test_a_new_month_with_no_change_does_not_create_a_monthly(tmp_path: Path) -> None:
    store = _store(tmp_path)
    try:
        _seed(store)
        _ = _run(tmp_path, store, datetime(2026, 12, 6, 2, 0, tzinfo=UTC))
        second = _run(tmp_path, store, datetime(2027, 1, 3, 2, 0, tzinfo=UTC))

        assert not second.backup_written
        assert second.monthly is None
        monthly = list((tmp_path / "backup" / "monthly").iterdir())
        assert [path.name for path in monthly] == ["2026-12"]
    finally:
        store.close()


def test_a_changed_archive_keeps_one_nightly_and_two_monthlies(tmp_path: Path) -> None:
    store = _store(tmp_path)
    try:
        _seed(store)
        _ = _run(tmp_path, store, datetime(2026, 12, 6, 2, 0, tzinfo=UTC))

        _save_item(store, *_item("story-2", "The boatyard", "The dinghies at the yard."))
        january = _run(tmp_path, store, datetime(2027, 1, 3, 2, 0, tzinfo=UTC))
        assert january.backup_written
        assert january.monthly is not None

        _save_item(store, *_item("story-3", "The picnic", "A summer picnic."))
        february = _run(tmp_path, store, datetime(2027, 2, 3, 2, 0, tzinfo=UTC))

        assert [path.name for path in february.retained_nightly] == ["2027-02-03"]
        assert sorted(path.name for path in february.retained_monthly) == ["2027-01", "2027-02"]
        assert not (tmp_path / "backup" / "monthly" / "2026-12").exists()
    finally:
        store.close()


def test_the_drill_restores_the_newest_and_oldest_retained_dump(tmp_path: Path) -> None:
    store = _store(tmp_path)
    try:
        _seed(store)
        _ = _run(tmp_path, store, datetime(2026, 12, 6, 2, 0, tzinfo=UTC))
        _save_item(store, *_item("story-2", "The boatyard", "The dinghies."))
        _ = _run(tmp_path, store, datetime(2027, 1, 3, 2, 0, tzinfo=UTC))
        _save_item(store, *_item("story-3", "The picnic", "A picnic."))
        _ = _run(tmp_path, store, datetime(2027, 2, 3, 2, 0, tzinfo=UTC))

        report = NightlyJob(store, _paths(tmp_path)).drill()

        assert report.ok, report.findings
        assert len(report.restored) == 2
        assert {path.name for path in report.restored} == {"2027-02-03", "2027-01"}
    finally:
        store.close()


def test_the_banner_threshold_is_one_missed_night(tmp_path: Path) -> None:
    store = _store(tmp_path)
    try:
        marker = LastVerifiedExport.write(
            store.connection,
            exported_through=1,
            at="2026-12-05T02:00:00+00:00",
        )
        assert marker.at == "2026-12-05T02:00:00+00:00"
        continuity = Continuity.read(store.connection)
        assert continuity.to_dict(datetime(2026, 12, 5, 23, 0, tzinfo=UTC))["missed_nights"] == 0
        assert continuity.to_dict(datetime(2026, 12, 6, 3, 0, tzinfo=UTC))["missed_nights"] == 1
        assert continuity.missed_nights(datetime(2026, 12, 6, 3, 0, tzinfo=UTC)) == 1
    finally:
        store.close()


def test_a_never_verified_archive_reads_as_never(tmp_path: Path) -> None:
    store = _store(tmp_path)
    try:
        continuity = Continuity.read(store.connection)
        payload = continuity.to_dict(datetime(2026, 12, 6, tzinfo=UTC))
        assert payload["last_verified_export_at"] is None
        assert payload["missed_nights"] is None
    finally:
        store.close()


def test_the_published_continuity_file_carries_the_marker(tmp_path: Path) -> None:
    store = _store(tmp_path)
    try:
        now = datetime(2026, 12, 6, 2, 0, tzinfo=UTC)
        _ = LastVerifiedExport.write(store.connection, exported_through=7, at="2026-12-05T02:00:00+00:00")
        path = write_continuity(tmp_path, store.connection, now=now)
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["last_verified_export_at"] == "2026-12-05T02:00:00+00:00"
        assert data["exported_through"] == 7
        assert data["missed_nights"] == 1
        assert data["threshold_nights"] == 1
    finally:
        store.close()
