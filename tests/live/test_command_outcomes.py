"""C5e-vi — the outbox list is a fold of `command/*`, and a rebuild reproduces it.

A remote command is one row (TECHSPEC/05 §18.5): the Worker's drain writes
`received` (pending), the laptop's apply writes `applied`, or `rejected` with a
parked/rejected outcome. Dropping `commands` and replaying the log gives the
same list.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.archive.verify import Projections
from loft.live.store import LiveStore
from loft.records.records import Place


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _receive(
    change: Any, command_id: str, *, kind: str = "page.ticks", base: int | None = 3, actor: str = "pipeline"
) -> None:
    change.append(
        entity_kind="command",
        entity_id=command_id,
        event_type="received",
        entity_version=None,
        payload=json.dumps({"kind": kind, "base_version": base, "payload": {"ticks": [{"ordinal": 0}]}}),
    )


def _resolve(change: Any, command_id: str, event_type: str, **payload: Any) -> None:
    change.append(
        entity_kind="command",
        entity_id=command_id,
        event_type=event_type,
        entity_version=None,
        payload=json.dumps(payload),
    )


def test_a_received_command_is_pending(store: Any) -> None:
    with store.change(actor="pipeline") as change:
        _receive(change, "cmd-1")

    store.rebuild_all()

    (command,) = store.commands.all()
    assert (command.command_id, command.kind, command.outcome, command.base_version) == (
        "cmd-1",
        "page.ticks",
        "pending",
        3,
    )
    assert command.is_open
    assert json.loads(command.payload) == {"ticks": [{"ordinal": 0}]}
    assert command.actor_kind == "system" and command.actor_id == "pipeline"


def test_an_applied_command_is_applied(store: Any) -> None:
    with store.change(actor="pipeline") as change:
        _receive(change, "cmd-1")
    with store.change(actor="pipeline") as change:
        _resolve(change, "cmd-1", "applied", change_id="c-apply")

    store.rebuild_all()

    (command,) = store.commands.all()
    assert command.outcome == "applied" and not command.is_open


def test_a_parked_and_a_rejected_command_keep_their_outcome_and_reason(store: Any) -> None:
    with store.change(actor="pipeline") as change:
        _receive(change, "cmd-1")
        _receive(change, "cmd-2")
    with store.change(actor="pipeline") as change:
        _resolve(change, "cmd-1", "rejected", outcome="parked", reason="the page moved on")
        _resolve(change, "cmd-2", "rejected", outcome="rejected", reason="not a family member")

    store.rebuild_all()

    outcomes = [(command.command_id, command.outcome, command.reason) for command in store.commands.all()]
    assert outcomes == [
        ("cmd-1", "parked", "the page moved on"),
        ("cmd-2", "rejected", "not a family member"),
    ]


def test_a_rebuild_reproduces_the_list(store: Any) -> None:
    with store.change(actor="pipeline") as change:
        _receive(change, "cmd-1")
        _receive(change, "cmd-2")
    with store.change(actor="pipeline") as change:
        _resolve(change, "cmd-1", "applied", change_id="c-apply")
        _resolve(change, "cmd-2", "rejected", outcome="parked", reason="stale")

    store.rebuild_all()
    before = Projections.digest(store.connection)
    store.rebuild_all()

    assert Projections.digest(store.connection) == before
    assert [(command.command_id, command.outcome) for command in store.commands.all()] == [
        ("cmd-1", "applied"),
        ("cmd-2", "parked"),
    ]
    assert store.verify_chain() == ()


def test_an_applied_marker_alone_is_not_a_command(store: Any) -> None:
    """A change that came from a command writes `command/applied` for
    idempotency; with no `received` row it is a marker, not an outbox entry."""
    with store.change(actor="pipeline", command_id="cmd-marker") as change:
        change.places.save(Place.from_dict({"id": "pl-riverfield", "name": "Riverfield", "precision": "town"}))

    store.rebuild_all()

    assert store.commands.all() == ()


def test_a_rejected_event_without_an_outcome_fails_loudly(store: Any) -> None:
    """A rejection must say whether the command is parked or rejected; a
    missing outcome is a wire error, not a silent `rejected`."""
    with store.change(actor="pipeline") as change:
        _receive(change, "cmd-1")
    with store.change(actor="pipeline") as change:
        _resolve(change, "cmd-1", "rejected", reason="why")

    with pytest.raises(ValueError, match="needs its outcome"):
        store.rebuild_all()
