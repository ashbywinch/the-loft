"""C5e-iii — projection coverage: every written kind has a projector.

The rebuild is the proof that a projection is derived. It replays the
withdrawal markers like any other fold, and it refuses a kind it has no
projector for by name instead of skipping it — a new entity kind cannot land
without its table and its rebuild (TECHSPEC/05 §18.12.17).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.archive.verify import Projections
from loft.live.store import LiveStore
from loft.records.records import Person


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _person(person_id: str = "p-aria", name: str = "Aria Barlow") -> Person:
    return Person.from_dict({"id": person_id, "name": name, "status": "confirmed"})


def test_a_withdrawal_marker_survives_a_rebuild(store: Any) -> None:
    with store.change(actor="p-keeper") as change:
        change.people.save(_person())
    target = change.change_id
    withdrawal = store.withdraw(target, reason="a bad import", actor="p-keeper")
    store.rebuild_all()
    before = Projections.digest(store.connection)

    store.connection.execute("DELETE FROM withdrawals")
    store.rebuild_all()

    assert store.withdrawals.all() == (withdrawal,)
    assert Projections.digest(store.connection) == before


def test_a_rebuild_refuses_a_kind_with_no_projector(store: Any) -> None:
    with store.change(actor="p-editor") as change:
        change.people.save(_person())
        change.append(
            entity_kind="widget",
            entity_id="w-1",
            event_type="created",
            entity_version=1,
            payload="{}",
        )

    with pytest.raises(RuntimeError, match="no projector for event kind\\(s\\) 'widget'"):
        store.rebuild_all()

    assert store.people.get("p-aria") is not None  # the failed rebuild rolled back
