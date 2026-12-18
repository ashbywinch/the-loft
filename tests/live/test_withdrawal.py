"""C5a — withdrawing one change: the compensation, the marker and the rebuild.

A change that should never have been applied is undone by later events, never
by editing the log (TECHSPEC/05 §18.7). A record the change created is
tombstoned; a record it edited is restored from the payload before it; a later
edit to a field the withdrawal would overwrite is a conflict, listed in
`needs_attention` and refused unless the operator forces it. The compensation
events and the withdrawal marker are one change, the projections replay from
the log, and the old-shape exporters follow.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.archive.verify.projections import Projections
from loft.live.claim_row import ClaimOpening
from loft.live.errors import Conflict, NotFound
from loft.live.errors.withdrawal_refused import WithdrawalRefused
from loft.live.items import ContentInput
from loft.live.store import LiveStore
from loft.live.withdrawal.field_merge import FieldMerge
from loft.records.records import Item, Person


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _person(person_id: str = "p-aria", name: str = "Aria Barlow", bio: str = "") -> Person:
    return Person.from_dict({"id": person_id, "name": name, "bio": bio, "status": "confirmed"})


def _item(item_id: str = "i-letter") -> Item:
    return Item.from_dict(
        {
            "id": item_id,
            "type": "story",
            "title": "The flat",
            "date": "1960",
            "date_precision": "year",
            "status": "catalogued",
            "people": [{"id": "p-aria", "status": "confirmed"}],
            "places": [],
            "themes": [],
            "assets": [{"kind": "story", "file": "story.txt", "caption": "The story, verbatim"}],
        }
    )


def _story() -> tuple[ContentInput, ...]:
    return (ContentInput(kind="story", data=b"The words.\n", trust="confirmed"),)


def test_the_withdrawal_event_lands_once_and_names_its_target(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
    target = change.change_id

    withdrawal = store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert withdrawal.target_kind == "change"
    assert withdrawal.target_ref == target
    assert withdrawal.affected_change_ids == (target,)
    assert withdrawal.compensation_change_id != target
    assert withdrawal.needs_attention == ()
    assert withdrawal.reason == "a bad import"
    assert withdrawal.at.endswith("+00:00")
    events = store.events_for(withdrawal.withdrawal_id, entity_kind="withdrawal")
    assert [event["event_type"] for event in events] == ["withdrawn"]
    assert store.verify_chain() == ()


def test_a_created_person_is_tombstoned_and_the_log_keeps_it(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
    target = change.change_id

    store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert store.people.get("p-aria") is None
    assert [event["event_type"] for event in store.events_for("p-aria")] == ["created", "deleted"]


def test_a_created_place_is_tombstoned(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.places.save(_place())
    target = change.change_id

    store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert store.places.get("pl-riverfield") is None


def test_a_created_item_is_tombstoned_and_its_words_stay_in_the_content_store(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.items.save(_item(), content=_story(), files={"story.txt": b"The words.\n"})
    target = change.change_id
    sha = store.items.content_sha("i-letter", "story")

    store.withdraw(target, reason="a bad import", actor="p-keeper")

    tombstone = store.items.get("i-letter")
    assert tombstone is not None and tombstone.status == "deleted"
    assert store.items.content_sha("i-letter", "story") is None
    assert store.content.get(sha) == b"The words.\n"


def test_an_edited_person_is_restored_from_the_payload_before_the_change(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        first = change.people.save(_person())
    with store.change(actor="p-keeper") as change:
        change.people.save(_person(name="Aria B."), base=first.version)
    target = change.change_id

    store.withdraw(target, reason="a bad edit", actor="p-keeper")

    restored = store.people.require("p-aria")
    assert restored.name == "Aria Barlow"
    assert restored.version == 3
    assert [event["event_type"] for event in store.events_for("p-aria")] == [
        "created",
        "superseded",
        "superseded",
    ]


def test_a_later_edit_to_another_field_survives_the_restore(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        first = change.people.save(_person())
    with store.change(actor="p-keeper") as change:
        second = change.people.save(_person(name="Aria B."), base=first.version)
        target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.people.save(_person(name="Aria B.", bio="Grew up in Mallowfield."), base=second.version)

    store.withdraw(target, reason="a bad name edit", actor="p-keeper")

    restored = store.people.require("p-aria")
    assert restored.name == "Aria Barlow"
    assert restored.bio == "Grew up in Mallowfield."


def test_a_later_edit_to_the_withdrawn_field_is_listed_and_refused(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        first = change.people.save(_person())
    with store.change(actor="p-keeper") as change:
        second = change.people.save(_person(name="Aria B."), base=first.version)
        target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.people.save(_person(name="Aria C."), base=second.version)

    with pytest.raises(WithdrawalRefused) as caught:
        store.withdraw(target, reason="a bad name edit", actor="p-keeper")

    assert caught.value.needs_attention == ("person:p-aria:name",)
    assert store.people.require("p-aria").name == "Aria C."
    assert store.withdrawals.all() == ()
    assert [event["event_type"] for event in store.events_for("p-aria")] == [
        "created",
        "superseded",
        "superseded",
    ]


def test_force_restores_the_field_and_records_what_it_overwrote(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        first = change.people.save(_person())
    with store.change(actor="p-keeper") as change:
        second = change.people.save(_person(name="Aria B."), base=first.version)
        target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.people.save(_person(name="Aria C.", bio="A note."), base=second.version)

    withdrawal = store.withdraw(target, reason="a bad name edit", actor="p-keeper", force=True)

    assert withdrawal.needs_attention == ("person:p-aria:name",)
    restored = store.people.require("p-aria")
    assert restored.name == "Aria Barlow"
    assert restored.bio == "A note."


def test_two_records_in_one_change_are_compensated_in_the_one_change(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
        change.places.save(_place())
    target = change.change_id

    withdrawal = store.withdraw(target, reason="a bad import", actor="p-keeper")

    events = [
        event
        for event in store.connection.execute(
            "SELECT change_id, entity_kind FROM events WHERE event_type = 'deleted' ORDER BY seq"
        )
    ]
    assert [tuple(event) for event in events] == [
        (withdrawal.compensation_change_id, "person"),
        (withdrawal.compensation_change_id, "place"),
    ]


def test_a_kind_without_a_withdrawal_yet_is_refused_by_name(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.claims.open_claim(_claim())
    target = change.change_id

    with pytest.raises(WithdrawalRefused) as caught:
        store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert any("claim" in finding for finding in caught.value.needs_attention)
    assert store.claims.all() != ()


def test_an_unknown_change_is_refused(store: Any) -> None:
    with pytest.raises(NotFound):
        store.withdraw("no-such-change", reason="a bad import", actor="p-keeper")


def test_a_change_is_withdrawn_once(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
    target = change.change_id
    store.withdraw(target, reason="a bad import", actor="p-keeper")

    with pytest.raises(Conflict, match="already withdrawn"):
        store.withdraw(target, reason="again", actor="p-keeper")


def test_a_record_a_later_change_deleted_is_left_alone(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        first = change.people.save(_person())
    with store.change(actor="p-keeper") as change:
        change.people.save(_person(name="Aria B."), base=first.version)
    target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.people.delete("p-aria")

    with pytest.raises(Conflict, match="nothing to withdraw"):
        store.withdraw(target, reason="a bad edit", actor="p-keeper")


def test_the_rebuild_reproduces_the_withdrawn_state(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        first = change.people.save(_person())
        change.places.save(_place())
    with store.change(actor="p-keeper") as change:
        change.people.save(_person(name="Aria B."), base=first.version)
        change.people.save(_person(person_id="p-pip", name="Pip Barlow"))
    target = change.change_id

    store.withdraw(target, reason="a bad edit", actor="p-keeper")
    before = Projections.digest(store.connection)
    store.rebuild_all()
    assert Projections.digest(store.connection) == before


@pytest.mark.parametrize(
    ("prior", "bad", "current", "expected", "conflicts"),
    [
        ({"name": "A"}, {"name": "B"}, {"name": "B"}, {"name": "A"}, ()),
        ({"name": "A"}, {"name": "B"}, {"name": "B", "bio": "x"}, {"name": "A", "bio": "x"}, ()),
        ({"name": "A"}, {"name": "B"}, {"name": "C"}, {"name": "A"}, ("name",)),
        ({"name": "A", "bio": ""}, {"name": "B", "bio": ""}, {"name": "B", "bio": "y"}, {"name": "A", "bio": "y"}, ()),
        ({"name": "A"}, {"name": "B", "note": "n"}, {"name": "B", "note": "n"}, {"name": "A"}, ()),
        ({"name": "A"}, {}, {"name": "A"}, {"name": "A"}, ()),
        ({}, {"note": "n"}, {}, {}, ()),
    ],
)
def test_the_field_merge_restores_only_what_the_bad_change_touched(
    prior: dict[str, str],
    bad: dict[str, str],
    current: dict[str, str],
    expected: dict[str, str],
    conflicts: tuple[str, ...],
) -> None:
    outcome = FieldMerge(prior, bad, current).restore()
    assert outcome.restored == expected
    assert outcome.conflicts == conflicts


def _place(place_id: str = "pl-riverfield", name: str = "Riverfield") -> Any:
    from loft.records.records import Place

    return Place.from_dict({"id": place_id, "name": name, "precision": "town"})


def _claim(document_id: str = "b1/doc-1") -> ClaimOpening:
    return ClaimOpening(
        origin_kind="document",
        origin_id=document_id,
        subject_kind="document",
        subject_id=document_id,
        phase="disposition",
        evidence="the evidence",
    )


# -- C5b: a release, the pipeline kinds, and the work files -----------------


def _reading(text: str) -> Any:
    from loft.records.rows_reading import RowsReading

    return RowsReading(
        page="p1.jpg",
        width=100,
        height=200,
        lines=[{"index": 0, "text": text, "box": [1, 2, 3, 4], "orientation": 0, "box_source": "reader"}],
    )


def _batch(store: Any, tmp_path: Path) -> None:
    from loft.live.adopt_writes import AdoptWrites
    from loft.records.batch_record import BatchRecord

    record = BatchRecord(batch_id="adopt-0001", path=tmp_path / "pile", pages={"p1.jpg": "hash-1"})
    _ = AdoptWrites(store).register(record)
    registry = tmp_path / "registry"
    registry.mkdir(exist_ok=True)
    _ = (registry / "adopt-0001.json").write_text(json.dumps(record.to_dict()), encoding="utf-8")


def test_a_withdrawn_read_restores_the_page_and_its_work_files(store: Any, tmp_path: Path) -> None:
    from loft.archive.compat_pages import WorkExport
    from loft.live.tables import EventsTable
    from loft.pipeline.stage_writes import StageWrites

    _batch(store, tmp_path)
    work, registry = tmp_path / "work", tmp_path / "registry"
    stages = StageWrites(store, work, registry)
    stages.read("adopt-0001", "p1.jpg", _reading("draft"))
    store.app_version = "bad-1"
    stages.read("adopt-0001", "p1.jpg", _reading("wrong"))
    target = store.events_for("adopt-0001/p1.jpg", entity_kind="page")[-1]["change_id"]
    store.app_version = "test"

    store.withdraw(target, reason="a bad re-read", actor="p-keeper")
    blob = store.pages.reading_blob("adopt-0001/p1.jpg")
    assert blob is not None and blob.lines[0]["text"] == "draft"

    written = WorkExport(store, work, registry, events=EventsTable(store.connection)).write(change_id=target)
    assert written
    rows = work / "adopt-0001" / "ocr-guess" / "p1.rows.json"
    assert json.loads(rows.read_text(encoding="utf-8"))["lines"][0]["text"] == "draft"


def test_a_release_restores_every_edit_in_one_compensation_change(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        aria = change.people.save(_person())
        meg = change.people.save(_person(person_id="p-meg", name="Meg Barlow"))
    store.app_version = "bad-1"
    with store.change(actor="pipeline") as first_edit:
        first_edit.people.save(_person(name="Aria B."), base=aria.version)
    with store.change(actor="pipeline") as second_edit:
        second_edit.people.save(_person(person_id="p-meg", name="Meg B."), base=meg.version)
    store.app_version = "test"

    withdrawal = store.withdraw_release("bad-1", reason="a bad build", actor="p-keeper")

    assert withdrawal.target_kind == "release" and withdrawal.target_ref == "bad-1"
    assert withdrawal.affected_change_ids == (first_edit.change_id, second_edit.change_id)
    assert store.people.require("p-aria").name == "Aria Barlow"
    assert store.people.require("p-meg").name == "Meg Barlow"
    for person_id in ("p-aria", "p-meg"):
        last = store.events_for(person_id)[-1]
        assert last["change_id"] == withdrawal.compensation_change_id
        assert last["event_type"] == "superseded"


def test_a_release_is_withdrawn_once(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        first = change.people.save(_person())
    store.app_version = "bad-1"
    with store.change(actor="pipeline") as change:
        change.people.save(_person(name="Aria B."), base=first.version)
    store.app_version = "test"
    store.withdraw_release("bad-1", reason="a bad build", actor="p-keeper")

    with pytest.raises(Conflict, match="already withdrawn"):
        store.withdraw_release("bad-1", reason="again", actor="p-keeper")


def test_a_change_of_a_withdrawn_release_is_refused(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        first = change.people.save(_person())
    store.app_version = "bad-1"
    with store.change(actor="pipeline") as change:
        change.people.save(_person(name="Aria B."), base=first.version)
    bad = change.change_id
    store.app_version = "test"
    store.withdraw_release("bad-1", reason="a bad build", actor="p-keeper")

    with pytest.raises(Conflict, match="already withdrawn"):
        store.withdraw(bad, reason="a bad edit", actor="p-keeper")


def test_a_release_with_an_already_withdrawn_change_is_refused(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        first = change.people.save(_person())
    store.app_version = "bad-1"
    with store.change(actor="pipeline") as change:
        change.people.save(_person(name="Aria B."), base=first.version)
    bad = change.change_id
    store.app_version = "test"
    store.withdraw(bad, reason="a bad edit", actor="p-keeper")

    with pytest.raises(Conflict, match="already withdrawn"):
        store.withdraw_release("bad-1", reason="a bad build", actor="p-keeper")


def test_a_page_created_by_the_change_is_refused_by_name(store: Any, tmp_path: Path) -> None:
    _batch(store, tmp_path)
    target = store.events_for("adopt-0001/p1.jpg", entity_kind="page")[0]["change_id"]

    with pytest.raises(WithdrawalRefused) as caught:
        store.withdraw(target, reason="a bad adoption", actor="p-keeper")

    assert any("page" in finding and "no tombstone" in finding for finding in caught.value.needs_attention)
    assert any('make pipeline ARGS="process adopt-0001"' in finding for finding in caught.value.needs_attention)
    assert store.pages.get("adopt-0001/p1.jpg") is not None


def test_an_unknown_release_is_refused(store: Any) -> None:
    with pytest.raises(NotFound):
        store.withdraw_release("no-such-build", reason="a bad build", actor="p-keeper")


def _document(status: str = "review", item_id: str | None = None) -> Any:
    from loft.live.document_row import DocumentState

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


def test_a_created_document_is_tombstoned(store: Any) -> None:
    with store.change(actor="pipeline") as change:
        change.documents.save(_document(), ("adopt-0001/p1.jpg",))
    target = change.change_id

    store.withdraw(target, reason="a bad grouping", actor="p-keeper")

    assert store.documents.for_batch("adopt-0001") == ()
    assert store.events_for("adopt-0001/doc-1", entity_kind="document")[-1]["event_type"] == "deleted"


def _edge() -> Any:
    from loft.records.records import Relationship

    return Relationship.from_dict({"a": "p-meg", "b": "p-aria", "kind": "sibling"})


def test_a_withdrawn_merge_drops_the_alias_and_restores_the_record_and_its_edge(store: Any) -> None:
    from loft.live.identity import relationship_id

    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
        change.people.save(_person(person_id="p-meg", name="Meg Barlow"))
        edge = _edge()
        change.relationships.save(edge)
    with store.change(actor="p-keeper") as change:
        change.people.merge("p-meg", "p-aria", by="p-keeper")
    target = change.change_id
    assert store.aliases.get("person", "p-meg") == "p-aria"

    store.withdraw(target, reason="a bad merge", actor="p-keeper")

    assert store.aliases.get("person", "p-meg") is None
    assert store.people.require("p-meg").name == "Meg Barlow"
    assert store.people.require("p-aria").name == "Aria Barlow"
    assert [event["event_type"] for event in store.events_for("p-meg")] == ["created", "merged", "unmerged"]
    assert store.relationships.get(relationship_id(edge)) is not None
    assert [(edge.a, edge.b) for edge in store.relationships.all()] == [("p-meg", "p-aria")]
    before = Projections.digest(store.connection)
    store.rebuild_all()
    assert Projections.digest(store.connection) == before


def test_a_merge_with_later_edits_is_listed_and_refused(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
        change.people.save(_person(person_id="p-meg", name="Meg Barlow"))
    with store.change(actor="p-keeper") as change:
        change.people.merge("p-meg", "p-aria", by="p-keeper")
    target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.people.save(_person(person_id="p-meg", name="Meg Barlow", bio="A later note."), base=2)

    with pytest.raises(WithdrawalRefused) as caught:
        store.withdraw(target, reason="a bad merge", actor="p-keeper")

    assert any("later edits" in finding for finding in caught.value.needs_attention)
    assert store.aliases.get("person", "p-meg") == "p-aria"


# -- C5c: a merge is an identity-family verb, and its withdrawal is generic --


def _theme(theme_id: str, title: str, item_ids: list[str]) -> Any:
    from loft.records.theme import Theme

    return Theme.from_dict({"id": theme_id, "title": title, "items": [{"id": item_id} for item_id in item_ids]})


def _theme_edges(store: Any, theme_id: str) -> list[str]:
    rows = store.connection.execute(
        "SELECT item_id FROM theme_items WHERE theme_id = ? ORDER BY ordinal", (theme_id,)
    ).fetchall()
    return [row[0] for row in rows]


def test_a_withdrawn_place_merge_drops_the_alias_and_restores_both_records(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.places.save(_place())
        change.places.save(_place("pl-marble", "Marble"))
    with store.change(actor="p-keeper") as change:
        change.places.merge("pl-marble", "pl-riverfield", by="p-keeper")
    target = change.change_id
    assert store.aliases.get("place", "pl-marble") == "pl-riverfield"

    store.withdraw(target, reason="a bad merge", actor="p-keeper")

    assert store.aliases.get("place", "pl-marble") is None
    assert store.places.require("pl-marble").name == "Marble"
    assert store.places.require("pl-riverfield").name == "Riverfield"
    assert [event["event_type"] for event in store.events_for("pl-marble", entity_kind="place")] == [
        "created",
        "merged",
        "unmerged",
    ]
    assert [place.id for place in store.places.all()] == ["pl-riverfield", "pl-marble"]
    before = Projections.digest(store.connection)
    store.rebuild_all()
    assert Projections.digest(store.connection) == before


def test_a_withdrawn_theme_merge_restores_the_losers_child_rows(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.themes.save(_theme("t-ships", "The ships", ["object-2"]))
        change.themes.save(_theme("t-boats", "The boats", ["object-1"]))
    with store.change(actor="p-keeper") as change:
        change.themes.merge("t-boats", "t-ships", by="p-keeper")
    target = change.change_id

    store.withdraw(target, reason="a bad merge", actor="p-keeper")

    assert store.aliases.get("theme", "t-boats") is None
    assert store.themes.require("t-boats").title == "The boats"
    assert _theme_edges(store, "t-boats") == ["object-1"]
    assert _theme_edges(store, "t-ships") == ["object-2"]
    before = Projections.digest(store.connection)
    store.rebuild_all()
    assert Projections.digest(store.connection) == before


def test_a_merge_with_no_record_before_it_is_refused(store: Any) -> None:
    from loft.live.identity.merge import MergePayload

    with store.change(actor="sync") as change:
        change.append(
            entity_kind="place",
            entity_id="pl-ghost",
            event_type="merged",
            entity_version=1,
            payload=MergePayload({"id": "pl-ghost", "name": "Ghost"}, "pl-riverfield", "sync").to_json(),
        )
    target = change.change_id

    with pytest.raises(WithdrawalRefused) as caught:
        store.withdraw(target, reason="a bad merge", actor="p-keeper")

    assert any(
        "place pl-ghost" in finding and "no record before it" in finding for finding in caught.value.needs_attention
    )


def test_a_release_withdraws_the_merges_its_build_made(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.places.save(_place())
        change.places.save(_place("pl-marble", "Marble"))
    store.app_version = "bad-1"
    with store.change(actor="pipeline") as change:
        change.places.merge("pl-marble", "pl-riverfield", by="pipeline")
    store.app_version = "test"

    withdrawal = store.withdraw_release("bad-1", reason="a bad build", actor="p-keeper")

    assert withdrawal.affected_change_ids == (change.change_id,)
    assert store.aliases.get("place", "pl-marble") is None
    assert store.places.require("pl-marble").name == "Marble"
    assert store.events_for("pl-marble", entity_kind="place")[-1]["event_type"] == "unmerged"


# -- C5d: a withdrawn create's dependents ------------------------------------


def test_a_withdrawn_person_create_lists_the_item_that_names_them(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
    target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.items.save(_item(), content=_story(), files={"story.txt": b"The words.\n"})

    withdrawal = store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert "item i-letter still names person p-aria" in withdrawal.needs_attention
    assert store.people.get("p-aria") is None
    assert store.items.get("i-letter") is not None  # listed, never silently retargeted


def test_a_withdrawn_person_create_lists_the_edges_that_name_them(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
    target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.people.save(_person(person_id="p-meg", name="Meg Barlow"))
        change.relationships.save(_edge())

    withdrawal = store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert "relationship rel-p-meg-p-aria-sibling still names person p-aria" in withdrawal.needs_attention
    assert store.relationships.get("rel-p-meg-p-aria-sibling") is not None


def test_a_withdrawn_place_create_lists_the_residences_that_name_it(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.places.save(_place())
    target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.people.save(
            Person.from_dict(
                {
                    "id": "p-meg",
                    "name": "Meg Barlow",
                    "status": "confirmed",
                    "residence": [{"place": "pl-riverfield", "from": "1950"}],
                }
            )
        )

    withdrawal = store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert "person p-meg's residence still names place pl-riverfield" in withdrawal.needs_attention
    assert store.people.get("p-meg") is not None


def test_a_withdrawn_item_create_lists_the_theme_and_document_that_point_at_it(store: Any) -> None:
    from loft.records.theme import Theme

    with store.change(actor="p-keeper") as change:
        change.items.save(_item(), content=_story(), files={"story.txt": b"The words.\n"})
    target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.themes.save(Theme.from_dict({"id": "t-flat", "title": "The flat", "items": [{"id": "i-letter"}]}))
        change.documents.save(_document(status="confirmed", item_id="i-letter"), ("adopt-0001/p1.jpg",))

    withdrawal = store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert "theme t-flat still lists item i-letter" in withdrawal.needs_attention
    assert "document adopt-0001/doc-1 still confirms item i-letter" in withdrawal.needs_attention
    assert store.themes.get("t-flat") is not None


def test_a_withdrawn_document_create_lists_the_claim_open_on_it(store: Any) -> None:
    with store.change(actor="pipeline") as change:
        change.documents.save(_document(), ("adopt-0001/p1.jpg",))
    target = change.change_id
    with store.change(actor="import") as change:
        change.claims.open_claim(_claim("adopt-0001/doc-1"))
    claim_id = store.claims.all()[0].claim_id

    withdrawal = store.withdraw(target, reason="a bad grouping", actor="p-keeper")

    assert f"claim {claim_id} is open on document adopt-0001/doc-1" in withdrawal.needs_attention


def test_a_withdrawn_person_create_lists_a_kept_extraction_that_matches(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
    target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.items.save(
            Item.from_dict(
                {
                    "id": "i-letter",
                    "type": "story",
                    "title": "The flat",
                    "date": "1960",
                    "date_precision": "year",
                    "status": "catalogued",
                    "people": [],
                    "places": [],
                    "chat": {"extractions": [{"kind": "person", "name": "Aria", "match": "p-aria", "on": True}]},
                    "assets": [{"kind": "story", "file": "story.txt", "caption": "The story, verbatim"}],
                }
            ),
            content=_story(),
            files={"story.txt": b"The words.\n"},
        )

    withdrawal = store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert "item i-letter's kept extraction still matches person p-aria" in withdrawal.needs_attention


def test_a_dependent_created_by_the_same_change_is_not_listed(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
        change.items.save(_item(), content=_story(), files={"story.txt": b"The words.\n"})
    target = change.change_id

    withdrawal = store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert withdrawal.needs_attention == ()
    assert store.people.get("p-aria") is None and store.items.get("i-letter") is not None


def test_a_withdrawn_person_create_lists_a_later_merge_that_redirects_it(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
    target = change.change_id
    with store.change(actor="p-keeper") as change:
        change.people.save(_person(person_id="p-aria-b", name="Aria Barlow"))
        change.people.merge("p-aria", "p-aria-b", by="p-keeper")

    withdrawal = store.withdraw(target, reason="a bad import", actor="p-keeper")

    assert "a merge still redirects person p-aria to p-aria-b" in withdrawal.needs_attention
