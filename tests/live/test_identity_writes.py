"""B1 — the identity surface writes through the service (TECHSPEC/08 §19.4).

The ported identity scenarios: the archive's confirm/resolve/reject/promote
verbs and the review's four determinations, now one `Change` per action. The
suite runs on both stores, so the SQLite store and the memory store must agree
(TECHSPEC/08 §19.7).
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.store import LiveStore
from loft.records.records import GonePerson, Item, Person, Place, Relationship
from loft.records.theme import Theme


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _person(person_id: str = "p-alex", name: str = "Alex Hale", *, status: str = "confirmed") -> Person:
    return Person.from_dict({"id": person_id, "name": name, "status": status})


def _place(place_id: str = "pl-marlock", name: str = "Marlock", *, status: str = "confirmed") -> Place:
    return Place.from_dict({"id": place_id, "name": name, "status": status})


def _seed(store: Any, *records: Any) -> None:
    with store.change(actor="import") as change:
        for record in records:
            if isinstance(record, Person):
                change.people.save(record)
            elif isinstance(record, Place):
                change.places.save(record)
            elif isinstance(record, Theme):
                change.themes.save(record)


def _edge(a: str, b: str, kind: str = "spouse") -> Relationship:
    return Relationship.from_dict({"a": a, "b": b, "kind": kind, "label_a": "spouse", "label_b": "spouse"})


def _item(item_id: str = "letter-1", people: list[dict[str, str]] | None = None) -> Item:
    return Item.from_dict(
        {
            "id": item_id,
            "type": "letter",
            "title": "A letter",
            "date": "1960",
            "date_precision": "year",
            "status": "catalogued",
            "people": people if people is not None else [{"id": "p-alex", "status": "proposed"}],
            "places": [],
        }
    )


# -- confirm (ported from tests/test_archive.py) ----------------------------


def test_confirm_a_proposal_is_one_supersede(store: Any) -> None:
    _seed(store, _person(status="proposed"), _place())
    before = len(store.events_for("p-alex"))
    confirmed = store.identities.confirm_person("p-alex", actor="p-editor")
    assert confirmed.status == "confirmed"
    assert confirmed.version == 2
    events = store.events_for("p-alex")[before:]
    assert [event["event_type"] for event in events] == ["superseded"]
    assert len({event["change_id"] for event in events}) == 1
    assert store.people.require("p-alex").status == "confirmed"
    assert store.verify_chain() == ()


def test_confirm_normalises_a_proposals_default_basis(store: Any) -> None:
    """A proposal the importer stored with the default recollection basis must
    confirm as knowledge — never render as ``estimated`` in the old table."""
    _seed(
        store,
        Person.from_dict(
            {
                "id": "p-alex",
                "name": "Alex Hale",
                "status": "proposed",
                "basis": {"text": "the letter names him", "by": "Alex", "when": "2026-08-09"},
            }
        ),
    )
    confirmed = store.identities.confirm_person("p-alex", actor="p-editor")
    assert confirmed.basis == {
        "basis": "knowledge",
        "confidence": "certain",
        "text": "the letter names him",
        "by": "Alex",
        "when": "2026-08-09",
    }


def test_confirm_pins_the_relation_the_review_settled(store: Any) -> None:
    _seed(store, _person(status="proposed"))
    confirmed = store.identities.confirm_person("p-alex", relation="first cousin once removed", actor="p-editor")
    assert confirmed.relation == "first cousin once removed"
    assert store.people.require("p-alex").relation == "first cousin once removed"


def test_confirming_a_confirmed_person_writes_nothing(store: Any) -> None:
    _seed(store, _person())
    before = store.events_for("p-alex")
    assert store.identities.confirm_person("p-alex", actor="p-editor").version == 1
    assert store.events_for("p-alex") == before


def test_confirming_an_unknown_person_raises(store: Any) -> None:
    with pytest.raises(NotFound):
        store.identities.confirm_person("p-ghost", actor="p-editor")


# -- resolve: the review's four determinations ------------------------------


def test_resolve_attested_confirms_with_knowledge(store: Any) -> None:
    _seed(store, _person(status="proposed"))
    resolved = store.identities.resolve_person("p-alex", "attested", actor="p-editor")
    assert isinstance(resolved, Person)
    assert resolved.status == "confirmed"
    assert resolved.basis == {"basis": "knowledge", "confidence": "certain"}
    assert store.people.require("p-alex").status == "confirmed"
    assert store.verify_chain() == ()


def test_resolve_estimated_records_the_basis_verbatim(store: Any) -> None:
    _seed(store, _person(status="proposed"))
    basis = {"text": "Grandma used to say this was the case.", "by": "Alex", "when": "2026-08-09"}
    resolved = store.identities.resolve_person("p-alex", "estimated", basis, actor="p-editor")
    assert isinstance(resolved, Person)
    assert resolved.status == "confirmed"  # estimated is a rendering, not a status
    assert resolved.basis == {"basis": "recollection", "confidence": "possible", **basis}
    stored = store.people.require("p-alex")
    assert stored.basis == {"basis": "recollection", "confidence": "possible", **basis}
    assert len(store.events_for("p-alex")) == 2  # the seed's create, then one supersede
    assert store.verify_chain() == ()


def test_resolve_estimated_requires_a_basis(store: Any) -> None:
    _seed(store, _person(status="proposed"))
    with pytest.raises(ValueError, match="basis"):
        store.identities.resolve_person("p-alex", "estimated", actor="p-editor")
    assert store.people.require("p-alex").status == "proposed"


def test_resolve_pending_writes_nothing(store: Any) -> None:
    _seed(store, _person(status="proposed"))
    before = store.events_for("p-alex")
    resolved = store.identities.resolve_person("p-alex", "pending", actor="p-editor")
    assert isinstance(resolved, Person) and resolved.status == "proposed"
    assert store.events_for("p-alex") == before


def test_resolve_attested_on_a_confirmed_person_writes_nothing(store: Any) -> None:
    _seed(store, _person())
    before = store.events_for("p-alex")
    resolved = store.identities.resolve_person("p-alex", "attested", actor="p-editor")
    assert isinstance(resolved, Person) and resolved.status == "confirmed"
    assert store.events_for("p-alex") == before  # byte-identical versions would clutter the chain


def test_a_later_determination_supersedes_an_earlier_one(store: Any) -> None:
    _seed(store, _person())
    assert len(store.events_for("p-alex")) == 1
    estimated = store.identities.resolve_person("p-alex", "estimated", {"text": "she told me so"}, actor="p-editor")
    assert isinstance(estimated, Person)
    assert estimated.basis is not None and estimated.basis["basis"] == "recollection"
    assert len(store.events_for("p-alex")) == 2
    gone = store.identities.resolve_person("p-alex", "delete", actor="p-editor")
    assert isinstance(gone, GonePerson)
    assert store.people.get("p-alex") is None
    assert len(store.events_for("p-alex")) == 3
    assert [event["event_type"] for event in store.events_for("p-alex")] == ["created", "superseded", "deleted"]
    assert store.verify_chain() == ()


def test_resolve_delete_removes_the_person_and_their_edges_in_one_change(store: Any) -> None:
    _seed(store, _person(), _person("p-robin", "Quentin Whitlock"))
    with store.change(actor="import") as change:
        change.relationships.save(_edge("p-robin", "p-alex"))
    before = len(store.events_for("p-alex")) + len(
        store.events_for("rel-p-robin-p-alex-spouse", entity_kind="relationship")
    )
    gone = store.identities.resolve_person("p-alex", "delete", actor="p-editor")
    assert isinstance(gone, GonePerson)
    assert store.people.get("p-alex") is None
    assert store.relationships.get("rel-p-robin-p-alex-spouse") is None
    after = len(store.events_for("p-alex")) + len(
        store.events_for("rel-p-robin-p-alex-spouse", entity_kind="relationship")
    )
    assert after - before == 2
    assert len({event["change_id"] for event in store.events_for("p-alex")}) == 2  # the seed, then the delete
    assert store.verify_chain() == ()


def test_resolve_an_unknown_person_returns_none_and_writes_nothing(store: Any) -> None:
    assert store.identities.resolve_person("p-ghost", "delete", actor="p-editor") is None
    assert store.events_for("p-ghost") == []


def test_a_stale_base_is_refused_with_the_current_value(store: Any) -> None:
    _seed(store, _person())
    with pytest.raises(StaleVersion) as caught, store.change(actor="p-editor") as change:
        change.people.save(_person(name="Other"), base=0)
    assert caught.value.current is not None
    assert store.people.require("p-alex").name == "Alex Hale"


def test_a_failed_identity_change_rolls_back(store: Any) -> None:
    _seed(store, _person(status="proposed"), _place())
    with pytest.raises(RuntimeError), store.change(actor="p-editor") as change:
        change.people.reject("p-alex")
        raise RuntimeError("boom")
    assert store.people.require("p-alex").status == "proposed"
    assert [event["event_type"] for event in store.events_for("p-alex")] == ["created"]


# -- reject: a proposal the review did not confirm --------------------------


def test_reject_a_proposal_keeps_the_row_and_marks_it_rejected(store: Any) -> None:
    _seed(store, _person(status="proposed"))
    rejected = store.identities.reject_person("p-alex", actor="p-editor")
    assert rejected.status == "rejected"
    stored = store.people.require("p-alex")
    assert stored.status == "rejected"  # the row stays; the log keeps the proposal
    assert [event["event_type"] for event in store.events_for("p-alex")] == ["created", "rejected"]
    assert store.verify_chain() == ()


def test_a_rejected_proposal_is_terminal(store: Any) -> None:
    _seed(store, _person(status="proposed"))
    store.identities.reject_person("p-alex", actor="p-editor")
    events = store.events_for("p-alex")
    resolved = store.identities.resolve_person("p-alex", "attested", actor="p-editor")
    assert isinstance(resolved, Person) and resolved.status == "rejected"
    assert store.events_for("p-alex") == events  # nothing revives a rejected record


def test_reject_a_confirmed_person_is_refused(store: Any) -> None:
    _seed(store, _person())
    with pytest.raises(Conflict):
        store.identities.reject_person("p-alex", actor="p-editor")
    assert store.people.require("p-alex").status == "confirmed"


def test_reject_a_place_keeps_the_row_marked_rejected(store: Any) -> None:
    _seed(store, _place(status="proposed"))
    rejected = store.identities.reject_place("pl-marlock", actor="p-editor")
    assert rejected.status == "rejected"
    assert store.places.require("pl-marlock").status == "rejected"


def test_reject_refuses_a_proposal_a_catalogued_item_still_names(store: Any) -> None:
    _seed(store, _person(status="proposed"))
    with store.change(actor="import") as change:
        change.items.save(_item(), files={})
    with pytest.raises(Conflict, match="letter-1"):
        store.identities.reject_person("p-alex", actor="p-editor")
    assert store.people.require("p-alex").status == "proposed"


# -- propose: the identification pass's new records --------------------------


def test_propose_writes_every_new_record_in_one_change(store: Any) -> None:
    written = store.identities.propose(
        people=(_person("p-alex", status="confirmed"),),
        places=(_place("pl-marlow", "Marlow", status="proposed"),),
        actor="import",
    )
    assert written == 2
    assert store.people.require("p-alex").status == "proposed"  # a proposal is proposed, whatever the caller said
    assert store.places.require("pl-marlow").status == "proposed"
    assert [event["event_type"] for event in store.events_for("p-alex")] == ["created"]


def test_propose_never_rewrites_a_record_the_store_holds(store: Any) -> None:
    """The pass's proposal for an id the table already carries is a no-op —
    a standing record is never downgraded to a proposal."""
    _seed(store, _person())
    events = store.events_for("p-alex")
    assert store.identities.propose(people=(_person("p-alex", status="proposed"),), actor="import") == 0
    assert store.people.require("p-alex").status == "confirmed"
    assert store.events_for("p-alex") == events


# -- promote: a queued proposal joins the table as confirmed ----------------


def test_promote_a_proposal_confirms_it(store: Any) -> None:
    _seed(store, _person(status="proposed"), _place(status="proposed"))
    promoted = store.identities.promote_person("p-alex", actor="p-editor")
    assert promoted.status == "confirmed"
    assert store.people.require("p-alex").status == "confirmed"
    assert store.identities.promote_place("pl-marlock", actor="p-editor").status == "confirmed"


def test_promote_an_unknown_person_raises(store: Any) -> None:
    with pytest.raises(NotFound):
        store.identities.promote_person("p-ghost", actor="p-editor")


def test_promote_a_confirmed_person_is_refused(store: Any) -> None:
    _seed(store, _person())
    with pytest.raises(Conflict):
        store.identities.promote_person("p-alex", actor="p-editor")


# -- merge: the loser redirects to the survivor ------------------------------


def test_merge_records_the_alias_and_one_merged_event(store: Any) -> None:
    _seed(store, _person(), _person("p-alexander", "Alexander Hale"))
    before = len(store.events_for("p-alexander"))
    survivor = store.identities.merge_people("p-alexander", "p-alex", by="p-editor", actor="p-editor")
    assert survivor.id == "p-alex"
    events = store.events_for("p-alexander")[before:]
    assert [event["event_type"] for event in events] == ["merged"]
    assert store.aliases.get("person", "p-alexander") == "p-alex"
    assert store.people.require("p-alexander").status == "confirmed"  # the loser's row stays for the log
    assert [person.id for person in store.people.all()] == ["p-alex"]
    assert store.verify_chain() == ()


def test_merge_moves_the_losers_edges_to_the_survivor(store: Any) -> None:
    _seed(
        store, _person("p-robin", "Robin Hale"), _person("p-sam", "Sam Hale"), _person("p-alexander", "Alexander Hale")
    )
    with store.change(actor="import") as change:
        change.relationships.save(_edge("p-sam", "p-alexander", "parent"))
    store.identities.merge_people("p-alexander", "p-robin", by="p-editor", actor="p-editor")
    assert store.relationships.get("rel-p-sam-p-alexander-parent") is None
    moved = store.relationships.get("rel-p-sam-p-robin-parent")
    assert moved is not None and (moved.a, moved.b) == ("p-sam", "p-robin")
    store.rebuild_all()
    assert store.relationships.get("rel-p-sam-p-alexander-parent") is None
    assert store.relationships.get("rel-p-sam-p-robin-parent") is not None
    assert store.aliases.get("person", "p-alexander") == "p-robin"
    assert store.verify_chain() == ()


def test_merge_refuses_a_loser_a_catalogued_item_still_names(store: Any) -> None:
    _seed(store, _person(), _person("p-alexander", "Alexander Hale"))
    with store.change(actor="import") as change:
        change.items.save(_item(), files={})
    with pytest.raises(Conflict, match="letter-1"):
        store.identities.merge_people("p-alex", "p-alexander", by="p-editor", actor="p-editor")
    assert store.aliases.get("person", "p-alex") is None


def test_merge_needs_a_known_survivor(store: Any) -> None:
    _seed(store, _person())
    with pytest.raises(NotFound):
        store.identities.merge_people("p-alex", "p-ghost", by="p-editor", actor="p-editor")


def test_the_merge_payload_names_the_record_and_decodes_the_legacy_key() -> None:
    from loft.live.identity.merge import MergePayload

    assert MergePayload({"id": "p-meg"}, "p-aria", "p-keeper").to_dict() == {
        "record": {"id": "p-meg"},
        "merged_into": "p-aria",
        "by": "p-keeper",
    }
    legacy = MergePayload.from_dict({"person": {"id": "p-meg"}, "merged_into": "p-aria", "by": "p-keeper"})
    assert legacy.record == {"id": "p-meg"}


# -- merge is an identity-family verb, not a person verb ---------------------


def test_a_place_merge_redirects_the_loser_and_leaves_the_survivor(store: Any) -> None:
    from loft.archive.export.identity_tables import places_table

    _seed(store, _place(), _place("pl-marble", "Marble"))
    survivor = store.places.require("pl-marlock")
    with store.change(actor="p-editor") as change:
        change.places.merge("pl-marble", "pl-marlock", by="p-editor")

    assert store.aliases.get("place", "pl-marble") == "pl-marlock"
    assert [place.id for place in store.places.all()] == ["pl-marlock"]
    assert store.places.get("pl-marble") is not None  # the loser's row stays for the log
    assert store.places.require("pl-marlock") == survivor
    assert [place["id"] for place in places_table(store).to_dict()["places"]] == ["pl-marlock"]
    assert [event["event_type"] for event in store.events_for("pl-marble", entity_kind="place")] == [
        "created",
        "merged",
    ]
    assert store.verify_chain() == ()


def test_a_theme_merge_keeps_both_themes_and_their_curated_edges(store: Any) -> None:
    _seed(
        store,
        Theme.from_dict({"id": "t-ships", "title": "The ships", "items": [{"id": "object-2"}]}),
        Theme.from_dict({"id": "t-boats", "title": "The boats", "items": [{"id": "object-1"}]}),
    )
    with store.change(actor="p-editor") as change:
        change.themes.merge("t-boats", "t-ships", by="p-editor")

    assert [theme.id for theme in store.themes.all()] == ["t-ships"]
    assert store.themes.require("t-ships").title == "The ships"
    assert _theme_edges(store, "t-ships") == ["object-2"]  # the survivor's own entries are untouched
    assert _theme_edges(store, "t-boats") == ["object-1"]  # the loser's record and edges stay for the log


def test_an_identity_merge_into_itself_is_refused(store: Any) -> None:
    _seed(store, _place())
    with store.change(actor="p-editor") as change, pytest.raises(Conflict):
        change.places.merge("pl-marlock", "pl-marlock", by="p-editor")
    assert store.aliases.get("place", "pl-marlock") is None


def test_a_place_merge_rebuilds_from_the_log(store: Any) -> None:
    _seed(store, _place(), _place("pl-marble", "Marble"))
    with store.change(actor="p-editor") as change:
        change.places.merge("pl-marble", "pl-marlock", by="p-editor")

    store.rebuild_all()

    assert store.aliases.get("place", "pl-marble") == "pl-marlock"
    assert [place.id for place in store.places.all()] == ["pl-marlock"]
    assert store.verify_chain() == ()


def test_rebuild_replays_rejection_and_merge(store: Any) -> None:
    _seed(
        store,
        _person("p-robin", "Robin Hale"),
        _person(status="proposed"),
        _person("p-alexander", "Alexander Hale"),
        _place(status="proposed"),
    )
    store.identities.reject_person("p-alex", actor="p-editor")
    store.identities.reject_place("pl-marlock", actor="p-editor")
    store.identities.merge_people("p-alexander", "p-robin", by="p-editor", actor="p-editor")
    store.rebuild_all()
    assert store.people.require("p-alex").status == "rejected"
    assert store.places.require("pl-marlock").status == "rejected"
    assert store.aliases.get("person", "p-alexander") == "p-robin"
    assert store.verify_chain() == ()


# -- the one writer, even under concurrent requests -------------------------


def test_concurrent_determinations_serialize_and_lose_nothing(store: Any) -> None:
    """The server runs sync routes in a thread pool: two decisions at once
    must both land, one after the other — never a nested BEGIN or a lost
    event."""
    _seed(store, _person(status="proposed"), _person("p-other", "Other Hale", status="proposed"))
    errors: list[Exception] = []

    def decide(person_id: str, decision: str) -> None:
        try:
            store.identities.resolve_person(person_id, decision, {"text": "told to me"}, actor="p-editor")
        except Exception as error:  # noqa: BLE001 — the test reports every failure
            errors.append(error)

    threads = [
        threading.Thread(target=decide, args=("p-alex", "estimated")),
        threading.Thread(target=decide, args=("p-other", "attested")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors
    assert store.people.require("p-alex").basis is not None
    assert store.people.require("p-other").basis == {"basis": "knowledge", "confidence": "certain"}
    assert store.verify_chain() == ()


def _theme_edges(store: Any, theme_id: str) -> list[str]:
    rows = store.connection.execute(
        "SELECT item_id FROM theme_items WHERE theme_id = ? ORDER BY ordinal", (theme_id,)
    ).fetchall()
    return [row[0] for row in rows]


# -- a theme owns its curated edges -----------------------------------------


def test_deleting_a_theme_removes_its_rows_and_its_edges(store: Any) -> None:
    """The theme's `items` live twice: in the record and as the child table's
    ordinal edges. Deleting the theme must take both — and the log must keep
    the event (the projection is a projection)."""
    theme = Theme.from_dict({"id": "t-boats", "title": "The boats", "items": [{"id": "object-1"}, {"id": "letter-2"}]})
    _seed(store, theme)
    assert _theme_edges(store, "t-boats") == ["object-1", "letter-2"]
    with store.change(actor="p-editor") as change:
        change.themes.delete("t-boats")
    assert store.themes.get("t-boats") is None
    assert _theme_edges(store, "t-boats") == []
    assert [event["event_type"] for event in store.events_for("t-boats", entity_kind="theme")] == ["created", "deleted"]
    assert store.verify_chain() == ()


def test_a_deleted_theme_stays_gone_through_a_rebuild(store: Any) -> None:
    """The rebuild replays the delete too: a theme deleted in the log never
    comes back and its edges stay removed."""
    _seed(store, Theme.from_dict({"id": "t-boats", "title": "The boats", "items": [{"id": "object-1"}]}))
    with store.change(actor="p-editor") as change:
        change.themes.delete("t-boats")
    store.rebuild_identities()
    assert store.themes.get("t-boats") is None
    assert _theme_edges(store, "t-boats") == []


def test_a_theme_keeps_its_status_through_the_store(store: Any) -> None:
    with store.change(actor="p-editor") as change:
        change.themes.save(Theme.from_dict({"id": "t-boats", "title": "The boats", "status": "proposed"}))

    assert store.themes.require("t-boats").status == "proposed"
    assert store.themes.all()[0].status == "proposed"
