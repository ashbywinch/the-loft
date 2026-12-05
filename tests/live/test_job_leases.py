"""C2 — a machine pass's job is a lease.

The four facts the increment promises: a job survives a restart (its rows and
events replay), a lease decides which pass is alive, a failed pass is visible
and retried a bounded number of times, and a killed pass returns to pending.
The suite runs on both stores (TECHSPEC/08 §19.7).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.live.errors import LeaseLost
from loft.live.job_writes import JobWrites
from loft.live.store import LiveStore

BATCH = "adopt-0001"
NOW = "2026-12-05T10:00:00+00:00"
LATER = "2026-12-05T10:02:00+00:00"  # past a 60-second lease


@pytest.fixture(params=["sqlite", "memory"])
def store(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Any]:
    if request.param == "sqlite":
        live = LiveStore.create(tmp_path / "loft.db", app_version="test")
    else:
        live = LiveStore.in_memory(app_version="test")
    yield live
    live.close()


def _begin(writes: JobWrites, owner: str = "pass-a", now: str = NOW) -> Any:
    return writes.begin(BATCH, owner=owner, ttl_seconds=60, now=now)


def test_a_claim_is_a_running_job_with_a_lease(store: Any) -> None:
    writes = JobWrites(store)
    job = _begin(writes)

    assert job is not None
    assert (job.status, job.attempts, job.lease_owner) == ("running", 1, "pass-a")
    assert job.lease_until > NOW
    assert writes.alive(BATCH, now=NOW)
    assert not writes.alive(BATCH, now=LATER)  # the clock, not a pid, decides


def test_a_second_pass_cannot_claim_a_live_lease(store: Any) -> None:
    writes = JobWrites(store)
    first = _begin(writes, "pass-a")

    assert first is not None
    assert _begin(writes, "pass-b") is None
    assert _begin(writes, "pass-a") is None  # the same owner is not a second claim either


def test_a_killed_pass_returns_to_pending_and_the_next_attempt_takes_it(store: Any) -> None:
    writes = JobWrites(store)
    first = _begin(writes, "pass-a")
    assert first is not None

    assert writes.expire(now=LATER) == (first.job_id,)
    assert store.jobs.require(first.job_id).status == "pending"
    assert not writes.alive(BATCH, now=LATER)

    second = _begin(writes, "pass-b", now=LATER)

    assert second is not None
    assert second.job_id == first.job_id  # the work, not a new row
    assert (second.status, second.attempts, second.lease_owner) == ("running", 2, "pass-b")
    with pytest.raises(LeaseLost):
        _ = writes.finish(first.job_id, owner="pass-a")  # the killed pass cannot close it
    done = writes.finish(second.job_id, owner="pass-b")
    assert done is not None and done.status == "done"


def test_a_failed_pass_is_visible_and_retried_to_the_limit(store: Any) -> None:
    writes = JobWrites(store)
    first = _begin(writes, "pass-a")
    assert first is not None

    failed = writes.fail(first.job_id, owner="pass-a", error="the model was unreachable")

    assert failed is not None
    assert (failed.status, failed.last_error) == ("failed", "the model was unreachable")
    assert store.jobs.latest("batch", BATCH) == failed

    retry = _begin(writes, "pass-b")
    assert retry is not None and retry.attempts == 2
    _ = writes.fail(retry.job_id, owner="pass-b", error="again")
    third = _begin(writes, "pass-c")
    assert third is not None and third.attempts == 3
    _ = writes.fail(third.job_id, owner="pass-c", error="still failing")

    assert _begin(writes, "pass-d") is None  # visible at the limit, never retried silently


def test_a_completed_pass_starts_a_new_job_for_the_next_work(store: Any) -> None:
    writes = JobWrites(store)
    first = _begin(writes, "pass-a")
    assert first is not None
    _ = writes.finish(first.job_id, owner="pass-a")

    second = _begin(writes, "pass-b")

    assert second is not None
    assert second.job_id != first.job_id
    assert second.attempts == 1


def test_renew_extends_only_the_owners_lease(store: Any) -> None:
    writes = JobWrites(store)
    job = _begin(writes, "pass-a")
    assert job is not None

    with pytest.raises(LeaseLost):
        _ = writes.renew(job.job_id, owner="pass-b", now=NOW)
    renewed = writes.renew(job.job_id, owner="pass-a", ttl_seconds=600, now=LATER)

    assert renewed is not None
    assert renewed.lease_until > job.lease_until
    assert writes.alive(BATCH, now=LATER)


def test_a_malformed_lease_is_dead_and_the_next_claim_takes_it(store: Any) -> None:
    """A lease nobody can parse proves nothing; the next claim takes the work
    over rather than trusting it (the claim's one change is the guard)."""
    writes = JobWrites(store)
    job = _begin(writes, "pass-a")
    assert job is not None
    store.connection.execute("UPDATE jobs SET lease_until = 'not-a-time' WHERE job_id = ?", (job.job_id,))
    store.connection.commit()

    assert not store.jobs.require(job.job_id).is_live(NOW)
    second = _begin(writes, "pass-b")

    assert second is not None
    assert (second.job_id, second.lease_owner, second.attempts) == (job.job_id, "pass-b", 2)


def test_expire_is_idempotent(store: Any) -> None:
    writes = JobWrites(store)
    job = _begin(writes, "pass-a")
    assert job is not None

    assert writes.expire(now=LATER) == (job.job_id,)
    events = len(store.events_for(job.job_id, entity_kind="job"))
    assert writes.expire(now=LATER) == ()
    assert len(store.events_for(job.job_id, entity_kind="job")) == events


def test_the_lease_and_attempts_survive_a_rebuild(store: Any) -> None:
    writes = JobWrites(store)
    job = _begin(writes, "pass-a")
    assert job is not None
    _ = writes.expire(now=LATER)

    store.rebuild_all()

    restored = store.jobs.require(job.job_id)
    assert (restored.status, restored.attempts, restored.lease_owner) == ("pending", 1, "")
    assert store.verify_chain() == ()
