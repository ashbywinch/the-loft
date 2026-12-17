"""C3 — search is an FTS5 projection off the write lock.

The index lives in the live database (`search_docs` + `search`) and is
rebuilt from the event log; the published index (`search.json`) is derived
from the same documents so the app's hits do not change. A write commits
without touching the index; the projector catches up afterwards.

The suite runs on both stores (TECHSPEC/08 §19.7).
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, override

import pytest

from loft.live.export.archive_view import ArchiveView
from loft.live.items import ContentInput
from loft.live.search import SearchSource
from loft.live.store import LiveStore
from tools.archive import Archive
from tools.projection import projection_json
from tools.records import Item, Person, Place
from tools.shared_engine import SharedEngine
from tools.store import DiskStore
from tools.theme import Theme

PEOPLE = (
    Person.from_dict({"id": "p-aria", "name": "Aria Barlow", "aliases": ["Gran"], "bio": "Wrote weekly letters."}),
    Person.from_dict({"id": "p-meg", "name": "Meg Barlow", "bio": "Aria and Jack's daughter."}),
)
PLACES = (Place.from_dict({"id": "pl-mallowfield", "name": "Mallowfield", "note": "The clock shop."}),)
THEMES = (Theme.from_dict({"id": "t-letters", "title": "The letters home", "items": []}),)


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _item(
    item_id: str,
    *,
    title: str,
    story: str = "",
    description: str = "",
    status: str = "catalogued",
    people: list[dict[str, str]] | None = None,
    places: list[dict[str, str]] | None = None,
    themes: list[dict[str, str]] | None = None,
) -> tuple[Item, tuple[ContentInput, ...], dict[str, bytes]]:
    assets = []
    content: tuple[ContentInput, ...] = ()
    files: dict[str, bytes] = {}
    if story:
        assets.append({"kind": "story", "file": "story.txt", "caption": "The story, verbatim"})
        content = (ContentInput(kind="story", data=story.encode("utf-8"), trust="confirmed"),)
        files = {"story.txt": story.encode("utf-8")}
    raw: dict[str, Any] = {
        "id": item_id,
        "type": "story",
        "title": title,
        "date": "1960",
        "date_precision": "year",
        "status": status,
        "people": people or [],
        "places": places or [],
        "themes": themes or [],
        "assets": assets,
    }
    if description:
        raw["description"] = description
    return Item.from_dict(raw), content, files


def _save_item(store: Any, item: Item, content: tuple[ContentInput, ...], files: dict[str, bytes]) -> Item:
    with store.change(actor="import") as change:
        return change.items.save(item, content=content, files=files)


def _seed(store: Any) -> None:
    with store.change(actor="import") as change:
        for person in PEOPLE:
            change.people.save(person)
        for place in PLACES:
            change.places.save(place)
        for theme in THEMES:
            change.themes.save(theme)
    _save_item(
        store,
        *_item(
            "letter-1",
            title="A letter from the clock shop",
            story="We visited Walter in Mallowfield and heard the clocks.",
            people=[{"id": "p-aria", "status": "confirmed"}],
            places=[{"id": "pl-mallowfield", "status": "confirmed"}],
        ),
    )
    _save_item(
        store,
        *_item(
            "story-1",
            title="The boatyard summer",
            story="Dad built the dinghies; Mum brought the picnic.",
            description="A Riverfield summer.",
        ),
    )


def test_a_write_does_not_touch_the_index(store: Any) -> None:
    """The change's transaction writes the event and the rows only; the FTS
    update is never inside it (TECHSPEC/05 18.4)."""
    _save_item(store, *_item("letter-1", title="A letter", story="The clocks."))

    assert store.search.cursor() == 0
    assert store.search.documents() == ()
    assert store.search.refresh() > 0
    assert store.search.cursor() > 0
    assert [doc.entity_id for doc in store.search.documents()] == ["letter-1"]


def test_a_query_returns_the_item_and_its_identity(store: Any) -> None:
    _seed(store)
    _ = store.search.refresh()

    hits = store.search.query("Mallowfield")
    assert {(hit.entity_kind, hit.entity_id) for hit in hits} == {
        ("item", "letter-1"),
        ("place", "pl-mallowfield"),
    }
    assert store.search.query("dinghies")[0].entity_id == "story-1"


def test_the_published_index_is_the_fts_documents(store: Any, tmp_path: Path) -> None:
    """The app's `search.json` and the live FTS index are the same documents —
    the published index is DB-derived, so the client's hits cannot drift."""
    _seed(store)
    _ = store.search.refresh()
    files = projection_json(ArchiveView(store, Archive(DiskStore(tmp_path / "files"))))
    published = {
        (document["kind"], document["id"], document["text"])
        for document in json.loads(files["search.json"])["documents"]
    }
    indexed = {(document.kind, document.entity_id, document.text) for document in store.search.documents()}
    assert published == indexed


def test_every_query_word_must_appear(store: Any) -> None:
    _seed(store)
    _ = store.search.refresh()

    assert [hit.entity_id for hit in store.search.query("Walter clocks")] == ["letter-1"]
    assert store.search.query("Walter dinghies") == ()
    assert store.search.query("and or not") == ()


def test_the_hits_match_the_review_search_on_the_same_items(store: Any) -> None:
    """Parity with the shared review search: the same query set returns the
    same item ids. The docs carry no description or refs here, so the text
    index and the shared engine's search see the same title and story."""
    reference: list[dict[str, Any]] = []
    for item, content, files in (
        _item("letter-1", title="A letter from the clock shop", story="We visited Walter in 1916."),
        _item("story-1", title="The boatyard summer", story="Dad built the dinghies at the yard."),
        _item("story-2", title="A quiet winter", story="We stayed home and read."),
    ):
        _save_item(store, item, content, files)
        reference.append({**item.raw, "story": content[0].data.decode("utf-8")})
    _ = store.search.refresh()
    for query in ("Walter", "dinghies", "boatyard summer", "winter", "nothing"):
        expected = set(SharedEngine.run("search_review_items", {"items": reference, "query": query, "limit": 100}))
        actual = {hit.entity_id for hit in store.search.query(query, limit=100) if hit.entity_kind == "item"}
        assert actual == expected, query


def test_a_tombstone_leaves_the_index(store: Any) -> None:
    item, content, files = _item("letter-1", title="A letter", story="The clocks.")
    saved = _save_item(store, item, content, files)
    _ = store.search.refresh()
    assert [doc.entity_id for doc in store.search.documents()] == ["letter-1"]

    with store.change(actor="import") as change:
        _ = change.items.save(
            Item.from_dict(
                {
                    "id": "letter-1",
                    "type": "story",
                    "title": "A letter",
                    "status": "deleted",
                    "reason": "x",
                }
            ),
            base=saved.version,
        )

    _ = store.search.refresh()
    assert store.search.documents() == ()
    assert store.search.query("clocks") == ()


def test_a_renamed_person_reindexes_the_items_that_name_them(store: Any) -> None:
    _seed(store)
    _ = store.search.refresh()
    assert {hit.entity_id for hit in store.search.query("Aria")} == {"letter-1", "p-aria", "p-meg"}

    with store.change(actor="import") as change:
        current = change.people.require("p-aria")
        _ = change.people.save(Person.from_dict({"id": "p-aria", "name": "Nora Whitlock"}), base=current.version)

    _ = store.search.refresh()
    assert {hit.entity_id for hit in store.search.query("Aria")} == {"p-meg"}
    assert {hit.entity_id for hit in store.search.query("Whitlock")} == {"letter-1", "p-aria"}


def test_rebuild_replays_the_index_and_the_digest_is_equal(store: Any) -> None:
    _seed(store)
    _ = store.search.refresh()
    before = store.search.digest()
    events = store.search.cursor()

    store.rebuild_all()

    assert store.search.digest() == before
    assert store.search.cursor() == events
    assert {hit.entity_id for hit in store.search.query("Mallowfield")} == {"letter-1", "pl-mallowfield"}
    assert store.verify_chain() == ()


class _HeldSource(SearchSource):
    """A source that pauses mid-build, before the index takes the write lock."""

    def __init__(self, store: Any) -> None:
        super().__init__(store)
        self.building = threading.Event()
        self.release = threading.Event()

    @override
    def build(self, dirty: Any) -> Any:
        self.building.set()
        assert self.release.wait(5), "the test did not release the projector"
        return super().build(dirty)


def test_a_write_does_not_wait_for_the_index(store: Any) -> None:
    """The projector's expensive half runs outside the writer's lock: while
    it is building, another change commits."""
    _save_item(store, *_item("letter-1", title="A letter", story="The clocks."))
    held = _HeldSource(store)
    store.search.source = held
    refreshed: list[int] = []

    thread = threading.Thread(target=lambda: refreshed.append(store.search.refresh()))
    thread.start()
    try:
        assert held.building.wait(5), "the projector never started building"
        _save_item(store, *_item("story-1", title="A second story", story="The boats."))
    finally:
        held.release.set()
        thread.join(5)

    assert not thread.is_alive()
    assert refreshed and refreshed[0] > 0
    assert store.items.get("story-1") is not None  # the write committed while the index built
    assert store.search.refresh() > 0  # the write's event is the next batch
    assert {hit.entity_id for hit in store.search.query("boats")} == {"story-1"}
