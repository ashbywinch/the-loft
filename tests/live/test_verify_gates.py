"""C5e-i — the store's validity gates: content shas and document authority.

`loft verify --gates` re-checks what the write seam promises: every content
blob hashes to its sha (a flipped byte is caught), and a confirmed document
names a live item — the document cannot be confirmed into nothing
(TECHSPEC/05 §18.12's content-addressing and document-authority gates).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from loft.archive.verify.gates import Gates
from loft.cli.cli import main
from loft.live.document_row import DocumentState
from loft.live.items import ContentInput
from loft.live.store import LiveStore
from loft.records.records import Item, Person


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _item(item_id: str = "i-letter") -> Item:
    return Item.from_dict(
        {
            "id": item_id,
            "type": "story",
            "title": "The flat",
            "date": "1960",
            "date_precision": "year",
            "status": "catalogued",
            "people": [],
            "places": [],
            "assets": [{"kind": "story", "file": "story.txt", "caption": "The story, verbatim"}],
        }
    )


def _tombstone(item_id: str = "i-letter") -> Item:
    return Item.from_dict(
        {"id": item_id, "type": "story", "title": "The flat", "status": "deleted", "reason": "withdrawn"}
    )


def _story() -> tuple[ContentInput, ...]:
    return (ContentInput(kind="story", data=b"The words.\n", trust="confirmed"),)


def _document(*, item_id: str | None, status: str = "confirmed") -> DocumentState:
    return DocumentState(
        document_id="adopt-0001/doc-1",
        item_id=item_id,
        batch_id="adopt-0001",
        doc_index=1,
        title=None,
        date_json=None,
        date=None,
        date2=None,
        date_precision=None,
        status=status,
        greeting=None,
        signoff=None,
        text_sha=None,
        confirmed_at=None,
    )


def _stored_item(store: Any) -> None:
    with store.change(actor="import") as change:
        change.items.save(_item(), content=_story(), files={"story.txt": b"The words.\n"})


def test_a_clean_store_passes_the_gates(store: Any) -> None:
    _stored_item(store)
    with store.change(actor="import") as change:
        change.documents.save(_document(item_id="i-letter"), ("adopt-0001/p1.jpg",))

    assert Gates(store).findings() == ()


def test_a_flipped_content_byte_is_a_finding(store: Any) -> None:
    store.connection.execute(
        "INSERT INTO content (sha256, mime, size, bytes, path, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        ("0" * 64, "text/plain", 3, b"bad", None, datetime.now(UTC).isoformat()),
    )

    findings = Gates(store).findings()

    assert findings == (f"content {'0' * 64} does not match its bytes",)


def test_a_confirmed_document_with_a_blank_item_is_a_finding(store: Any) -> None:
    """The seam refuses this state and the row CHECK refuses NULL; a blank id
    written by a bug is what the gate catches."""
    _stored_item(store)
    with store.change(actor="import") as change:
        change.documents.save(_document(item_id="i-letter"), ("adopt-0001/p1.jpg",))
    store.connection.execute("UPDATE documents SET item_id = '' WHERE document_id = 'adopt-0001/doc-1'")

    assert Gates(store).findings() == ("document adopt-0001/doc-1 is confirmed without an item",)


def test_a_confirmed_document_into_a_missing_item_is_a_finding(store: Any) -> None:
    with store.change(actor="import") as change:
        change.documents.save(_document(item_id="i-ghost"), ("adopt-0001/p1.jpg",))

    assert Gates(store).findings() == (
        "document adopt-0001/doc-1 is confirmed into item i-ghost, which the store does not hold",
    )


def test_a_confirmed_document_into_a_withdrawn_item_is_a_finding(store: Any) -> None:
    _stored_item(store)
    with store.change(actor="import") as change:
        change.documents.save(_document(item_id="i-letter"), ("adopt-0001/p1.jpg",))
    with store.change(actor="import") as change:
        change.items.save(_tombstone(), base=1)

    assert Gates(store).findings() == ("document adopt-0001/doc-1 is confirmed into item i-letter, which is deleted",)


def test_a_draft_document_without_an_item_is_not_a_finding(store: Any) -> None:
    with store.change(actor="import") as change:
        change.documents.save(_document(item_id=None, status="review"), ("adopt-0001/p1.jpg",))

    assert Gates(store).findings() == ()


def test_the_gates_run_from_the_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "loft.db"
    store = LiveStore.create(path, app_version="test")
    try:
        with store.change(actor="import") as change:
            change.documents.save(_document(item_id="i-ghost"), ("adopt-0001/p1.jpg",))
    finally:
        store.close()

    assert main(["verify", "--gates", "--path", str(path)]) == 1
    output = capsys.readouterr().out
    assert "document adopt-0001/doc-1 is confirmed into item i-ghost" in output


# -- C5e-iv: every event says who acted --------------------------------------


def _person(person_id: str = "p-aria") -> Person:
    return Person.from_dict({"id": person_id, "name": "Aria Barlow", "status": "confirmed"})


def test_a_known_person_actor_passes(store: Any) -> None:
    with store.change(actor="p-aria") as change:
        change.people.save(_person())
    with store.change(actor="p-aria") as change:
        change.places.save(_place("pl-riverfield"))

    assert Gates(store).findings() == ()


def test_a_reserved_machine_id_passes(store: Any) -> None:
    with store.change(actor="pipeline") as change:
        change.places.save(_place("pl-riverfield"))

    assert Gates(store).findings() == ()


def test_an_unknown_person_actor_is_a_finding(store: Any) -> None:
    with store.change(actor="p-ghost") as change:
        change.places.save(_place("pl-riverfield"))

    assert Gates(store).findings() == ("event actor p-ghost is not a person the store holds",)


def test_a_system_id_outside_the_reserved_set_is_a_finding(store: Any) -> None:
    store.connection.execute(
        """INSERT INTO events (event_id, change_id, entity_kind, entity_id, event_no, entity_version,
               event_type, payload, payload_schema, recorded_at, actor_kind, actor_id, command_id,
               app_version, prev_hash, hash)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            "e-fake",
            "c-fake",
            "place",
            "pl-ghost",
            1,
            1,
            "created",
            "{}",
            1,
            datetime.now(UTC).isoformat(),
            "system",
            "robot",
            None,
            "test",
            None,
            "h-fake",
        ),
    )

    assert Gates(store).findings() == ("event actor 'robot' is a system id, but not a reserved one",)


def _place(place_id: str) -> Any:
    from loft.records.records import Place

    return Place.from_dict({"id": place_id, "name": "Riverfield", "precision": "town"})


def test_an_unknown_actor_kind_is_a_finding(store: Any) -> None:
    """The current schema's CHECK refuses a third kind; a restored or foreign
    database can still carry one, so the gate is exhaustive."""
    store.connection.execute("PRAGMA ignore_check_constraints = ON")
    try:
        store.connection.execute(
            """INSERT INTO events (event_id, change_id, entity_kind, entity_id, event_no, entity_version,
                   event_type, payload, payload_schema, recorded_at, actor_kind, actor_id, command_id,
                   app_version, prev_hash, hash)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                "e-fake-kind",
                "c-fake-kind",
                "place",
                "pl-ghost",
                1,
                1,
                "created",
                "{}",
                1,
                datetime.now(UTC).isoformat(),
                "widget",
                "x",
                None,
                "test",
                None,
                "h-fake-kind",
            ),
        )
    finally:
        store.connection.execute("PRAGMA ignore_check_constraints = OFF")

    assert Gates(store).findings() == ("event actor 'x' has an unknown actor kind 'widget'",)
