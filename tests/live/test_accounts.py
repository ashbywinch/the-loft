"""C6a — the LAN accounts mirror: invite, resolve, link, disable."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from loft.live.account_row import Account
from loft.live.errors import Conflict, NotFound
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


def _seed_people(store: Any) -> None:
    with store.change(actor="import") as change:
        change.people.save(Person.from_dict({"id": "p-alex", "name": "Alex Hale", "status": "confirmed"}))
        change.people.save(Person.from_dict({"id": "p-other", "name": "Other", "status": "confirmed"}))


def test_an_invited_account_resolves_to_its_person(store: Any) -> None:
    _seed_people(store)
    account = store.accounts.invite("Alex@Example.com", "p-alex", role="owner", account_id="acct-alex")

    assert account.email == "alex@example.com"
    assert account.person_id == "p-alex"
    assert account.role == "owner"
    assert account.is_active
    assert store.accounts.get("acct-alex") == account
    assert store.accounts.for_email("ALEX@example.com") == account
    assert store.accounts.for_email("nobody@example.com") is None


def test_an_account_can_be_linked_disabled_and_enabled(store: Any) -> None:
    _seed_people(store)
    store.accounts.invite("alex@example.com", "p-alex", account_id="acct-alex")
    linked = store.accounts.link_person("acct-alex", "p-other")
    disabled = store.accounts.disable("acct-alex", at="2026-01-01T00:00:00+00:00")
    assert linked.person_id == "p-other"
    assert disabled.disabled_at == "2026-01-01T00:00:00+00:00"
    assert not store.accounts.require("acct-alex").is_active
    enabled = store.accounts.enable("acct-alex")
    assert enabled.is_active
    assert [one.account_id for one in store.accounts.all()] == ["acct-alex"]


def test_an_invite_refuses_an_unknown_person_and_a_duplicate_email(store: Any) -> None:
    _seed_people(store)
    with pytest.raises(NotFound, match="p-missing"):
        store.accounts.invite("alex@example.com", "p-missing")
    store.accounts.invite("alex@example.com", "p-alex", account_id="acct-alex")
    with pytest.raises(Conflict, match="already exists"):
        store.accounts.invite("ALEX@example.com", "p-other")
    with pytest.raises(Conflict, match="acct-alex"):
        store.accounts.invite("other@example.com", "p-other", account_id="acct-alex")
    with pytest.raises(NotFound, match="p-missing"):
        store.accounts.link_person("acct-alex", "p-missing")


def test_the_mirror_reflects_a_remote_account_and_holds_the_person_and_email_uniques(store: Any) -> None:
    _seed_people(store)
    account = Account(
        account_id="acct-alex",
        person_id="p-alex",
        email="alex@example.com",
        role="viewer",
        created_at="2026-12-15T12:00:00+00:00",
        disabled_at="2026-12-15T12:01:00+00:00",
    )
    assert store.accounts.mirror(account) == account
    assert store.accounts.require("acct-alex") == account
    updated = Account(
        account_id="acct-alex",
        person_id="p-other",
        email="alex@example.com",
        role="owner",
        created_at=account.created_at,
        disabled_at=None,
    )
    assert store.accounts.mirror(updated) == updated
    assert store.accounts.require("acct-alex").role == "owner"
    with pytest.raises(NotFound, match="p-missing"):
        store.accounts.mirror(Account(**{**updated.to_dict(), "person_id": "p-missing"}))
    with pytest.raises(Conflict, match="already holds"):
        store.accounts.mirror(Account(**{**updated.to_dict(), "email": "renamed@example.com"}))
    with pytest.raises(Conflict, match="already exists"):
        store.accounts.mirror(Account(**{**updated.to_dict(), "account_id": "acct-other"}))
