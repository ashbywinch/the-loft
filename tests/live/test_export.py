# lucidlint: ignore-file fakefs the export reads a real archive/workspace and writes real
# files — C-level I/O, the testing standard's real-FS exception.
"""A8 — the human archive and the operational backup, on the migrated fixture."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from loft.archive.export import DateTree, ExportError, HumanArchive, date_text
from loft.archive.migrate import migrate
from loft.archive.operational import BackupError, OperationalBackup
from loft.archive.verify import Projections, tree_digest
from loft.live.identity_map import date_value
from loft.live.items import ContentInput
from loft.live.store import LiveStore
from loft.live.tables import EventsTable
from loft.records.loft_paths import LoftPaths
from loft.records.records import Item, Relationship
from tests.live.test_migrate import _fixture


def _migrated(tmp_path: Path) -> tuple[LiveStore, Path, Path, Path]:
    archive, workspace, marker = _fixture(tmp_path)
    store = LiveStore.create(tmp_path / "loft.db", app_version="test")
    migrate(store, archive_dir=archive, workspace=workspace, backup_marker=marker)
    return store, archive, workspace, marker


def _add_pending_item(store: LiveStore) -> None:
    item = Item.from_dict(
        {
            "id": "item-2",
            "type": "letter",
            "title": "A draft letter",
            "date": "1961",
            "date_precision": "year",
            "status": "catalogued",
            "transcription_status": "draft",
            "assets": [{"kind": "transcription", "file": "transcription.txt", "caption": "The transcription"}],
            "people": [],
            "places": [],
            "themes": [],
        }
    )
    with store.change(actor="import") as change:
        change.items.save(
            item,
            content=(ContentInput(kind="transcription", data=b"Draft words\n", trust="draft"),),
            files={"transcription.txt": b"Draft words\n"},
        )


def _add_draft_item(store: LiveStore) -> None:
    item = Item.from_dict(
        {
            "id": "item-3",
            "type": "story",
            "title": "An unfinished story",
            "date": "1962",
            "date_precision": "year",
            "status": "draft",
            "story": "The words of a draft.",
            "assets": [],
            "people": [],
            "places": [],
            "themes": [],
        }
    )
    with store.change(actor="import") as change:
        change.items.save(item)


def test_the_human_archive_writes_the_document_leg_and_its_views(tmp_path: Path) -> None:
    store, archive, workspace, _marker = _migrated(tmp_path)
    _add_pending_item(store)
    _add_draft_item(store)
    try:
        tree = tree_digest((archive, workspace / "registry", workspace / "work"))
        out = tmp_path / "human"
        report = HumanArchive(store, out).write()
        assert report.counts.items == 2  # item-1 and item-2; the draft item-3 is not browsable
        leaf = out / "documents" / "All Time" / "item-1"
        data = json.loads((leaf / "item.json").read_text(encoding="utf-8"))
        assert data["schema"] == 2
        assert (data["id"], data["type"], data["title"]) == ("item-1", "document", "The letter")
        assert data["date"]["from"] == {"year": 1960}
        assert data["date_text"] == "1960"
        assert data["transcription"] == "transcription.txt"
        assert (leaf / "transcription.txt").read_bytes() == b"Dear friend,\n\nThe words.\n"
        assert data["people"][0]["id"] == "p-1" and data["people"][0]["name"] == "Person One"
        assert data["assets"][0]["kind"] == "page"
        assert data["assets"][0]["sha256"] == hashlib.sha256(b"<svg xmlns='http://www.w3.org/2000/svg'/>").hexdigest()

        pending = json.loads((out / "documents" / "All Time" / "item-2" / "item.json").read_text(encoding="utf-8"))
        assert pending["transcription"] == "pending"
        assert not (out / "documents" / "All Time" / "item-2" / "transcription.txt").exists()
        assert not (out / "documents" / "All Time" / "item-3").exists()

        assert "Person One" in (out / "PEOPLE.md").read_text(encoding="utf-8")
        assert "The letter" in (out / "INDEX.md").read_text(encoding="utf-8")
        assert "The Loft" in (out / "README.md").read_text(encoding="utf-8")
        manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["counts"]["items"] == 2
        assert manifest["pages"][0]["batch"] == "batch-1"
        assert manifest["assets"][0]["kind"] == "page"

        subprocess.run(["sha256sum", "-c", "manifest.sha256"], cwd=out, check=True, capture_output=True)
        assert HumanArchive(store, out).verify().ok
        assert tree_digest((archive, workspace / "registry", workspace / "work")) == tree
    finally:
        store.close()


def test_the_export_refuses_the_live_tree(tmp_path: Path) -> None:
    store, _archive, _workspace, _marker = _migrated(tmp_path)
    try:
        with pytest.raises(ExportError):
            HumanArchive(store, LoftPaths.ARCHIVE_DIR).write()
        with pytest.raises(ExportError):
            HumanArchive(store, LoftPaths.WORKSPACE / "archive").write()
    finally:
        store.close()


def test_asserted_and_estimated_edges_export_but_a_proposed_edge_does_not(tmp_path: Path) -> None:
    store, _archive, _workspace, _marker = _migrated(tmp_path)
    with store.change(actor="import") as change:
        change.relationships.save(Relationship.from_dict({"a": "p-1", "b": "p-2", "kind": "parent"}))
        change.relationships.save(
            Relationship.from_dict({"a": "p-1", "b": "p-2", "kind": "sibling", "status": "estimated"})
        )
        change.relationships.save(
            Relationship.from_dict({"a": "p-1", "b": "p-2", "kind": "spouse", "status": "proposed"})
        )
    try:
        out = tmp_path / "human"
        HumanArchive(store, out).write()
        edges = json.loads((out / "relationships.json").read_text(encoding="utf-8"))["relationships"]
        assert [(edge["kind"], edge.get("estimated")) for edge in edges] == [
            ("parent", None),
            ("sibling", True),
        ]
        assert HumanArchive(store, out).verify().ok
    finally:
        store.close()


def test_the_date_tree_splits_at_the_document_count() -> None:
    items = tuple(
        Item.from_dict(
            {
                "id": f"item-{index:03d}",
                "type": "document",
                "title": f"Item {index}",
                "date": f"1963-{(index % 12) + 1:02d}-01",
                "date_precision": "exact",
                "status": "catalogued",
                "assets": [],
                "people": [],
                "places": [],
                "themes": [],
            }
        )
        for index in range(201)
    )
    tree = DateTree(items)
    leaves = Counter(tree.leaf(item) for item in items)
    assert len(leaves) == 2
    assert all(count >= int(201 * 0.4) for count in leaves.values())
    assert any("Before" in leaf for leaf in leaves)
    assert any("On or after" in leaf for leaf in leaves)


def test_date_text_renders_every_qualifier() -> None:
    assert date_text(date_value("1963-05-14", "exact")) == "14 May 1963"
    assert date_text(date_value("1963", "year")) == "1963"
    assert date_text(date_value("1963-05", "month")) == "May 1963"
    assert date_text(date_value("1963", "approx")) == "about 1963"
    assert date_text(date_value("1881", "before")) == "before 1881"
    assert date_text(date_value("1880", "between", "1881")) == "between 1880 and 1881"


def test_the_operational_backup_restores_an_equal_database(tmp_path: Path) -> None:
    store, archive, workspace, _marker = _migrated(tmp_path)
    _add_pending_item(store)
    _add_draft_item(store)
    try:
        tree = tree_digest((archive, workspace / "registry", workspace / "work"))
        out = tmp_path / "backup"
        report = OperationalBackup(store, out).write()
        assert (out / "db.sql").is_file()
        assert (out / "README.md").is_file()
        assert (out / "schema" / "truth.sql").is_file()
        assert (out / "migrations" / "0001.sql").is_file()
        assert (out / "vocabulary.json").is_file()
        assert (out / "db-manifest.json").is_file()
        assert report.counts["items"] == 3  # the backup keeps the draft too
        assert list((out / "content").rglob("*"))
        assert list((out / "events").glob("*.jsonl"))

        verification = OperationalBackup(store, out).verify()
        assert verification.ok
        assert verification.counts["items"] == 3
        restored = sqlite3.connect(":memory:")
        restored.row_factory = sqlite3.Row
        try:
            restored.executescript((out / "db.sql").read_text(encoding="utf-8"))
            assert Projections.digest(restored) == Projections.digest(store.connection)
        finally:
            restored.close()
        assert tree_digest((archive, workspace / "registry", workspace / "work")) == tree
    finally:
        store.close()


def test_the_backup_refuses_the_live_tree(tmp_path: Path) -> None:
    store, _archive, _workspace, _marker = _migrated(tmp_path)
    try:
        with pytest.raises(BackupError):
            OperationalBackup(store, LoftPaths.WORKSPACE / "backup").write()
        with pytest.raises(BackupError):
            OperationalBackup(store, LoftPaths.ARCHIVE_DIR).write()
    finally:
        store.close()


def test_the_manifests_are_content_addressed_not_clock_addressed(tmp_path: Path) -> None:
    """Two exports of the same archive share a content id and the last event's
    time; a write changes the id, and an older backup still verifies alone."""
    store, _archive, _workspace, _marker = _migrated(tmp_path)
    try:
        last_event_at = EventsTable(store.connection).all_by_seq()[-1]["recorded_at"]
        first = tmp_path / "backup-1"
        OperationalBackup(store, first).write()
        first_manifest = json.loads((first / "db-manifest.json").read_text(encoding="utf-8"))
        second = tmp_path / "backup-2"
        OperationalBackup(store, second).write()
        second_manifest = json.loads((second / "db-manifest.json").read_text(encoding="utf-8"))

        assert first_manifest["content_id"] == second_manifest["content_id"]
        assert first_manifest["exported_at"] == second_manifest["exported_at"] == last_event_at

        _add_pending_item(store)
        changed = tmp_path / "backup-3"
        OperationalBackup(store, changed).write()
        changed_manifest = json.loads((changed / "db-manifest.json").read_text(encoding="utf-8"))
        assert changed_manifest["content_id"] != first_manifest["content_id"]
        assert OperationalBackup(store, first).verify_standalone().ok
    finally:
        store.close()


# -- C5e-ii: the human archive states nothing unfinished ----------------------


def _add_proposed_person(store: LiveStore) -> None:
    from loft.records.records import Person

    with store.change(actor="import") as change:
        change.people.save(Person.from_dict({"id": "p-2", "name": "Proposed Person", "status": "proposed"}))


def _add_thinking_session(store: LiveStore) -> str:
    """One import-review session whose assistant message carries reasoning."""
    from loft.records.records import Session

    session = Session.from_dict(
        {
            "id": "import-thinking",
            "kind": "import-review",
            "title": "The import",
            "status": "pending",
            "current": "p-1",
            "attempts": [
                {
                    "started": "2026-01-01T00:00:00+00:00",
                    "messages": [
                        {"role": "assistant", "text": "Thanks", "when": "2026-01-01", "thinking": "raw verdict"},
                    ],
                    "decisions": [],
                }
            ],
        }
    )
    with store.change(actor="import") as change:
        change.reviews.save(session)
    return hashlib.sha256(b"raw verdict").hexdigest()


def _update_manifest(out: Path, name: str) -> None:
    """Record a tampered file's new sha, so the failure under test is the
    exclusion rather than the manifest."""
    digest = hashlib.sha256((out / name).read_bytes()).hexdigest()
    lines = [
        f"{digest}  {name}" if line.partition("  ")[2] == name else line
        for line in (out / "manifest.sha256").read_text(encoding="utf-8").splitlines()
    ]
    (out / "manifest.sha256").write_text("\n".join(line for line in lines if line) + "\n", encoding="utf-8")


def test_a_proposed_identity_is_not_exported_and_verify_refuses_one_added(tmp_path: Path) -> None:
    store, _archive, _workspace, _marker = _migrated(tmp_path)
    _add_proposed_person(store)
    try:
        out = tmp_path / "human"
        HumanArchive(store, out).write()
        people = json.loads((out / "people.json").read_text(encoding="utf-8"))["people"]
        assert [person["id"] for person in people] == ["p-1"]
        assert HumanArchive(store, out).verify().ok

        published = json.loads((out / "people.json").read_text(encoding="utf-8"))
        published["people"].append({"id": "p-2", "name": "Proposed Person", "status": "proposed"})
        (out / "people.json").write_text(
            json.dumps(published, sort_keys=True, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        _update_manifest(out, "people.json")

        check = HumanArchive(store, out).verify()
        assert not check.ok
        assert any("people.json holds p-2, which is not a confirmed record" in f for f in check.findings)
    finally:
        store.close()


def test_a_draft_transcript_is_not_exported_and_verify_refuses_one_planted(tmp_path: Path) -> None:
    store, _archive, _workspace, _marker = _migrated(tmp_path)
    _add_pending_item(store)
    try:
        out = tmp_path / "human"
        HumanArchive(store, out).write()
        leaf = out / "documents" / "All Time" / "item-2"
        assert json.loads((leaf / "item.json").read_text(encoding="utf-8"))["transcription"] == "pending"
        assert not (leaf / "transcription.txt").exists()
        assert HumanArchive(store, out).verify().ok

        (leaf / "transcription.txt").write_bytes(b"Draft words\n")
        _update_manifest(out, "documents/All Time/item-2/transcription.txt")

        check = HumanArchive(store, out).verify()
        assert not check.ok
        assert any("item item-2 transcription was exported despite being a draft" in f for f in check.findings)
    finally:
        store.close()


def test_a_thinking_blob_is_not_exported_and_verify_refuses_one_copied_in(tmp_path: Path) -> None:
    store, _archive, _workspace, _marker = _migrated(tmp_path)
    thinking_sha = _add_thinking_session(store)
    try:
        out = tmp_path / "human"
        HumanArchive(store, out).write()
        assert not any(
            hashlib.sha256(path.read_bytes()).hexdigest() == thinking_sha for path in out.rglob("*") if path.is_file()
        )
        assert HumanArchive(store, out).verify().ok

        planted = out / "documents" / "All Time" / "item-1" / "thinking.txt"
        planted.write_bytes(b"raw verdict")
        with (out / "manifest.sha256").open("a", encoding="utf-8") as manifest:
            manifest.write(f"{thinking_sha}  {planted.relative_to(out).as_posix()}\n")

        check = HumanArchive(store, out).verify()
        assert not check.ok
        assert f"thinking blob {thinking_sha} was exported" in check.findings

        backup = tmp_path / "backup"
        OperationalBackup(store, backup).write()
        assert any(path.name == thinking_sha for path in (backup / "content").rglob("*"))
    finally:
        store.close()
