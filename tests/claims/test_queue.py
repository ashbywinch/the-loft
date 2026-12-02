"""The review's claim queue is depth-first — a claim's fan-out is worked
before the next pre-existing claim."""

from __future__ import annotations

from tools.claims import Assertion, Claim, ClaimQueue, EntityRef, Evidence


def _claim(entity_id: str) -> Claim:
    """One document's existence claim about a person."""
    return Claim(
        id=f"doc-1:person:{entity_id}",
        assertion=Assertion(kind="existence", subject=EntityRef(kind="person", id=entity_id, name=entity_id)),
        source=Evidence(kind="document", item_id="doc-1", quote=f"{entity_id} was here."),
    )


def test_the_current_claim_is_always_the_front() -> None:
    queue = ClaimQueue().seeded((_claim("p-pearl"), _claim("p-dave")))
    assert queue.current is not None
    assert queue.current.id == "doc-1:person:p-pearl"
    assert queue.claims[1].id == "doc-1:person:p-dave"


def test_discovered_claims_are_worked_before_the_next_preexisting_claim() -> None:
    queue = ClaimQueue().seeded((_claim("p-pearl"), _claim("p-dave")))
    # Pearl's resolution surfaces Bill's marriage: its claims go to the FRONT,
    # so Bill is bottomed out before Dave
    queue = queue.discovered((_claim("p-bill"), _claim("event-marriage")))
    assert [claim.id for claim in queue.claims] == [
        "doc-1:person:p-bill",
        "doc-1:person:event-marriage",
        "doc-1:person:p-pearl",
        "doc-1:person:p-dave",
    ]
    assert queue.current is not None and queue.current.id == "doc-1:person:p-bill"


def test_advancing_drops_the_current_claim_and_an_emptied_queue_closes() -> None:
    queue = ClaimQueue().seeded((_claim("p-pearl"),))
    queue = queue.advanced()
    assert queue.current is None
    assert queue.closed()
