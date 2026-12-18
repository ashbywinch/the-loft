"""C1 — the review queue is claim rows.

The queue's four origins are today's open work: a pending import session, a
document awaiting review, a draft memory and a failed integrity check. The
import opens one claim each and is idempotent; resolving every claim closes the
queue; a reopen resolves the current claim and opens a new one. The suite runs
on both stores (TECHSPEC/08 §19.7).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.archive.import_claims import import_claims
from loft.live.claim_row import ClaimOpening, ClaimState
from loft.live.document_row import DocumentState
from loft.live.store import LiveStore
from loft.records.records import Item, Session


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _document(status: str = "review") -> DocumentState:
    return DocumentState(
        document_id="b1/doc-1",
        item_id=None,
        batch_id="b1",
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


def _draft() -> Item:
    return Item(
        {
            "id": "story-x",
            "type": "story",
            "title": "A memory",
            "date": "1960",
            "date_precision": "year",
            "status": "draft",
            "assets": [],
            "people": [],
            "places": [],
            "themes": [],
        }
    )


def _open_queues(store: Any) -> None:
    """One open item in each of today's queues."""
    with store.change(actor="test") as change:
        _ = change.documents.save(_document(), ("b1/p1.jpg",))
        _ = change.reviews.save(Session(id="s1", title="An import"))
        _ = change.items.save(_draft())


def _opening(origin: str = "document") -> ClaimOpening:
    return ClaimOpening(
        origin_kind=origin,
        origin_id=f"{origin}-1",
        subject_kind=origin,
        subject_id=f"{origin}-1",
        phase="disposition",
        evidence="the evidence",
    )


def test_a_claim_is_one_change_and_one_row(store: Any) -> None:
    with store.change(actor="test") as change:
        claim = change.claims.open_claim(_opening())
    assert claim.state == "open"
    assert store.claims.require(claim.claim_id) == claim
    assert [event["event_type"] for event in store.events_for(claim.claim_id, entity_kind="claim")] == ["opened"]
    assert store.claims.counts() == {"import": 0, "document": 1, "memory": 0, "integrity": 0}


def test_a_second_open_for_the_same_origin_writes_nothing(store: Any) -> None:
    with store.change(actor="test") as change:
        first = change.claims.open_claim(_opening())
    with store.change(actor="test") as change:
        again = change.claims.open_claim(_opening())
    assert again.claim_id == first.claim_id
    assert len(store.events_for(first.claim_id, entity_kind="claim")) == 1


def test_resolving_closes_the_entry_and_is_a_no_op_twice(store: Any) -> None:
    with store.change(actor="test") as change:
        claim = change.claims.open_claim(_opening())
        _ = change.claims.resolve(claim.claim_id)
    assert store.claims.open_claims() == ()
    assert store.claims.require(claim.claim_id).state == "resolved"
    with store.change(actor="test") as change:
        _ = change.claims.resolve(claim.claim_id)
    assert len(store.events_for(claim.claim_id, entity_kind="claim")) == 2  # opened, resolved


def test_a_reopen_opens_a_new_claim(store: Any) -> None:
    with store.change(actor="test") as change:
        first = change.claims.open_claim(_opening())
        _ = change.claims.resolve(first.claim_id)
        again = change.claims.reopen(first.claim_id)
    assert again.claim_id != first.claim_id
    assert again.state == "open"
    assert (again.origin_kind, again.origin_id) == (first.origin_kind, first.origin_id)
    assert again.phase == first.phase
    assert again.evidence_sha == first.evidence_sha
    assert [claim.claim_id for claim in store.claims.open_claims()] == [again.claim_id]
    assert [claim.claim_id for claim in store.claims.for_origin("document", "document-1")] == [
        first.claim_id,
        again.claim_id,
    ]


def test_the_import_opens_one_claim_per_queue_item_and_repeats_as_a_no_op(store: Any) -> None:
    _open_queues(store)

    report = import_claims(store, integrity_findings=("page 4's text disagrees with its item",))

    assert len(report.opened) == 4
    assert report.already == ()
    assert store.claims.counts() == {"import": 1, "document": 1, "memory": 1, "integrity": 1}
    second = import_claims(store, integrity_findings=("page 4's text disagrees with its item",))
    assert second.opened == ()
    assert second.already == report.opened


def test_resolving_every_claim_closes_the_queue(store: Any) -> None:
    _open_queues(store)
    _ = import_claims(store, integrity_findings=("a finding",))

    with store.change(actor="review") as change:
        for claim in change.claims.open_claims():
            _ = change.claims.resolve(claim.claim_id)

    assert store.claims.open_claims() == ()
    assert store.claims.counts() == {"import": 0, "document": 0, "memory": 0, "integrity": 0}


def test_a_resolved_origin_is_reopened_as_a_new_claim_by_the_import(store: Any) -> None:
    _open_queues(store)
    _ = import_claims(store)
    with store.change(actor="review") as change:
        for claim in change.claims.open_claims():
            _ = change.claims.resolve(claim.claim_id)

    report = import_claims(store)

    assert len(report.opened) == 3
    assert report.already == ()
    assert sum(store.claims.counts().values()) == 3


def test_the_queue_replays_from_the_event_log(store: Any) -> None:
    _open_queues(store)
    _ = import_claims(store, integrity_findings=("a finding",))
    before = store.claims.all()

    store.rebuild_all()

    assert store.claims.all() == before
    assert store.verify_chain() == ()


def test_a_claim_rejects_an_unknown_origin(store: Any) -> None:
    with pytest.raises(ValueError, match="unknown claim origin"):
        _ = ClaimState(
            claim_id="claim-x",
            origin_kind="email",
            origin_id="x",
            subject_kind="x",
            subject_id="x",
            phase="identity",
            state="open",
            evidence_sha="",
        )
