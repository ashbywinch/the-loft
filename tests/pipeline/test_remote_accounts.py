"""D1 — the laptop's account flow: invite, link, mirror sync and LAN use."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, override

import pytest

from loft.app.api.account_mirror import AccountMirror
from loft.app.api.remote_account import RemoteAccount
from loft.app.api.remote_accounts import RemoteAccounts, RemoteAccountsError, Transport
from loft.app.api.remote_response import RemoteResponse
from loft.live.errors import Conflict, NotFound
from loft.live.store import LiveStore
from loft.records.records import Person


class _RemoteFake(RemoteAccounts):
    """The Worker's account surface held in memory; subclasses the real client."""

    def __init__(self, accounts: list[RemoteAccount] | None = None) -> None:
        super().__init__("https://loft.example", "test-token")
        self.rows: dict[str, RemoteAccount] = {account.account_id: account for account in accounts or []}
        self.links: list[tuple[str, str]] = []

    @override
    def invite(self, email: str, *, role: str = "curator", account_id: str | None = None) -> RemoteAccount:
        if any(account.email == email.strip().casefold() for account in self.rows.values()):
            raise Conflict(f"an account already exists for {email}")
        account = RemoteAccount(
            account_id=account_id or f"acct-{len(self.rows) + 1}",
            email=email,
            subject=None,
            person_id=None,
            role=role,
            status="invited",
            invited_at="2026-12-15T12:00:00+00:00",
            activated_at=None,
            last_seen_at=None,
            updated_at="2026-12-15T12:00:00+00:00",
        )
        self.rows[account.account_id] = account
        return account

    @override
    def accounts(self, *, since: str | None = None) -> tuple[RemoteAccount, ...]:
        return tuple(account for account in self.rows.values() if since is None or account.updated_at >= since)

    @override
    def link_person(self, account_id: str, person_id: str) -> RemoteAccount:
        account = self.rows.get(account_id)
        if account is None:
            raise RemoteAccountsError(f"no account {account_id}")
        updated = replace(account, person_id=person_id, updated_at="2026-12-15T12:01:00+00:00")
        self.rows[account_id] = updated
        self.links.append((account_id, person_id))
        return updated

    @override
    def disable(self, account_id: str) -> RemoteAccount:
        account = self.rows.get(account_id)
        if account is None:
            raise RemoteAccountsError(f"no account {account_id}")
        updated = replace(account, status="disabled", updated_at="2026-12-15T12:02:00+00:00")
        self.rows[account_id] = updated
        return updated

    @override
    def enable(self, account_id: str) -> RemoteAccount:
        account = self.rows.get(account_id)
        if account is None:
            raise RemoteAccountsError(f"no account {account_id}")
        updated = replace(
            account,
            status="active" if account.subject else "invited",
            updated_at="2026-12-15T12:03:00+00:00",
        )
        self.rows[account_id] = updated
        return updated


def _remote_account(
    account_id: str,
    email: str,
    *,
    status: str = "active",
    person_id: str | None = None,
    subject: str | None = "google-sub",
    role: str = "curator",
    updated_at: str = "2026-12-15T12:00:00+00:00",
) -> RemoteAccount:
    return RemoteAccount(
        account_id=account_id,
        email=email,
        subject=subject,
        person_id=person_id,
        role=role,
        status=status,
        invited_at="2026-12-14T12:00:00+00:00",
        activated_at="2026-12-14T12:01:00+00:00" if subject else None,
        last_seen_at="2026-12-14T12:02:00+00:00" if subject else None,
        updated_at=updated_at,
    )


@pytest.fixture
def store() -> Any:
    live = LiveStore.in_memory(app_version="test")
    with live.change(actor="import") as change:
        change.people.save(Person.from_dict({"id": "p-aria", "name": "Aria Barlow", "email": "aria@example.com"}))
        change.people.save(Person.from_dict({"id": "p-other", "name": "Other Barlow", "email": "other@example.com"}))
    yield live
    live.close()


def _fake_transport(
    calls: list[tuple[str, str, dict[str, str], bytes | None]],
    responses: dict[tuple[str, str], tuple[int, Any]],
) -> Transport:
    def transport(method: str, url: str, headers: dict[str, str], body: bytes | None) -> RemoteResponse:
        calls.append((method, url, headers, body))
        path = url.split("https://loft.example", 1)[-1]
        status, payload = responses[(method, path)]
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        return RemoteResponse(status, raw)

    return transport


def test_remote_account_validates_and_round_trips_its_wire_shape() -> None:
    raw = {
        "account_id": "acct-aria",
        "email": "Aria@Example.com",
        "subject": "google-sub",
        "person_id": "p-aria",
        "role": "owner",
        "status": "active",
        "invited_at": "2026-12-14T12:00:00+00:00",
        "activated_at": "2026-12-14T12:01:00+00:00",
        "last_seen_at": None,
        "updated_at": "2026-12-14T12:02:00+00:00",
    }
    account = RemoteAccount.from_dict(raw)
    assert account.email == "aria@example.com"
    assert account.to_dict()["person_id"] == "p-aria"
    with pytest.raises(ValueError, match="role"):
        replace(account, role="admin")
    with pytest.raises(ValueError, match="status"):
        replace(account, status="pending")
    with pytest.raises(ValueError, match="email"):
        replace(account, email="not-an-email")


def test_remote_accounts_speaks_the_internal_wire_contract() -> None:
    calls: list[tuple[str, str, dict[str, str], bytes | None]] = []
    account = {
        "account_id": "acct-aria",
        "email": "aria@example.com",
        "subject": None,
        "person_id": None,
        "role": "curator",
        "status": "invited",
        "invited_at": "2026-12-15T12:00:00+00:00",
        "activated_at": None,
        "last_seen_at": None,
        "updated_at": "2026-12-15T12:00:00+00:00",
    }
    linked = {**account, "person_id": "p-aria", "status": "active", "subject": "sub-1"}
    disabled = {**linked, "status": "disabled"}
    responses = {
        ("POST", "/internal/accounts"): (201, account),
        ("GET", "/internal/accounts?since=2026-12-15T12%3A00%3A00%2B00%3A00"): (
            200,
            {"accounts": [account]},
        ),
        ("POST", "/internal/accounts/acct-aria/person"): (200, linked),
        ("POST", "/internal/accounts/acct-aria/disable"): (200, disabled),
        ("POST", "/internal/accounts/acct-aria/enable"): (200, linked),
    }
    remote = RemoteAccounts(
        "https://loft.example/",
        "service-secret",
        transport=_fake_transport(calls, responses),
    )
    assert remote.invite("aria@example.com").account_id == "acct-aria"
    assert remote.accounts(since="2026-12-15T12:00:00+00:00")[0].email == "aria@example.com"
    assert remote.link_person("acct-aria", "p-aria").person_id == "p-aria"
    assert remote.disable("acct-aria").status == "disabled"
    assert remote.enable("acct-aria").status == "active"
    assert calls[0][0:2] == ("POST", "https://loft.example/internal/accounts")
    assert calls[0][2]["Authorization"] == "Bearer service-secret"
    assert json.loads(calls[0][3] or b"{}") == {"email": "aria@example.com", "role": "curator"}
    assert json.loads(calls[2][3] or b"{}") == {"person_id": "p-aria"}

    failing = RemoteAccounts(
        "https://loft.example",
        "service-secret",
        transport=lambda method, url, headers, body: RemoteResponse(
            403,
            json.dumps({"type": "about:blank", "title": "Forbidden", "detail": "this account is disabled"}).encode(
                "utf-8"
            ),
        ),
    )
    with pytest.raises(RemoteAccountsError, match="403.*this account is disabled"):
        failing.accounts()
    assert RemoteAccounts.from_env({}) is None
    with pytest.raises(RemoteAccountsError, match="set both"):
        RemoteAccounts.from_env({RemoteAccounts.URL_ENV: "https://loft.example"})
    configured = RemoteAccounts.from_env(
        {
            RemoteAccounts.URL_ENV: "https://loft.example",
            RemoteAccounts.TOKEN_ENV: "token",
        }
    )
    assert configured is not None and configured.base_url == "https://loft.example"


def test_invite_writes_d1_and_the_mirror_for_the_same_account(store: LiveStore) -> None:
    remote = _RemoteFake()
    mirror = AccountMirror(store, remote)
    account = mirror.invite("New@Example.com", "p-aria", role="owner", account_id="acct-new")
    assert account.account_id == "acct-new"
    assert account.email == "new@example.com"
    assert account.person_id == "p-aria"
    assert account.role == "owner"
    assert account.created_at == "2026-12-15T12:00:00+00:00"
    assert store.accounts.require("acct-new") == account
    assert remote.rows["acct-new"].person_id == "p-aria"
    assert remote.links == [("acct-new", "p-aria")]
    with pytest.raises(NotFound, match="p-missing"):
        mirror.invite("other@example.com", "p-missing")


def test_sync_links_active_accounts_proposes_new_people_and_mirrors_state(store: LiveStore) -> None:
    remote = _RemoteFake(
        [
            _remote_account("acct-aria", "aria@example.com", person_id="p-aria"),
            _remote_account("acct-cousin", "Cousin@Example.com", role="viewer"),
            _remote_account(
                "acct-other",
                "other@example.com",
                person_id="p-other",
                status="disabled",
                updated_at="2026-12-15T12:02:00+00:00",
            ),
            _remote_account(
                "acct-new", "new@example.com", status="invited", subject=None, updated_at="2026-12-15T12:00:00+00:00"
            ),
        ]
    )
    mirror = AccountMirror(store, remote)
    synced = mirror.sync()
    assert {account.account_id for account in synced} == {"acct-aria", "acct-cousin", "acct-other"}

    aria = store.accounts.require("acct-aria")
    assert aria.person_id == "p-aria" and aria.is_active
    other = store.accounts.require("acct-other")
    assert other.person_id == "p-other" and other.disabled_at == "2026-12-15T12:02:00+00:00"
    cousin = store.accounts.for_email("cousin@example.com")
    assert cousin is not None and cousin.account_id == "acct-cousin" and cousin.is_active
    assert cousin.person_id is not None and cousin.person_id.startswith("p-cousin")
    proposed = store.people.get(cousin.person_id)
    assert proposed is not None
    assert proposed.status == "proposed" and proposed.email == "cousin@example.com"
    assert remote.rows["acct-cousin"].person_id == cousin.person_id
    assert store.accounts.for_email("new@example.com") is None

    people_before = len(store.people.all())
    links_before = len(remote.links)
    again = mirror.sync()
    assert len(again) == 3
    assert len(store.people.all()) == people_before
    assert len(remote.links) == links_before


def test_sync_repairs_a_stale_person_link_and_refuses_a_conflicting_email(store: LiveStore) -> None:
    stale = _RemoteFake([_remote_account("acct-x", "x@example.com", person_id="p-missing")])
    synced = AccountMirror(store, stale).sync()
    assert [account.account_id for account in synced] == ["acct-x"]
    repaired = store.accounts.require("acct-x")
    assert repaired.person_id is not None and repaired.person_id.startswith("p-x")
    assert stale.rows["acct-x"].person_id == repaired.person_id
    person = store.people.get(repaired.person_id)
    assert person is not None and person.status == "proposed" and person.email == "x@example.com"

    stale_disabled = _RemoteFake(
        [_remote_account("acct-old", "old@example.com", status="disabled", person_id="p-missing")]
    )
    assert AccountMirror(store, stale_disabled).sync() == ()
    assert store.accounts.get("acct-old") is None
    assert stale_disabled.links == []

    store.accounts.invite("aria@example.com", "p-aria", account_id="acct-local")
    conflict = _RemoteFake([_remote_account("acct-remote", "aria@example.com", person_id="p-aria")])
    with pytest.raises(Conflict, match="acct-local"):
        AccountMirror(store, conflict).sync()

    with pytest.raises(RemoteAccountsError, match="not configured"):
        AccountMirror(store, None).sync()


def test_link_disable_and_enable_follow_the_remote_and_the_mirror(store: LiveStore) -> None:
    remote = _RemoteFake([_remote_account("acct-aria", "aria@example.com", person_id="p-aria")])
    mirror = AccountMirror(store, remote)
    mirror.sync()
    assert mirror.link("acct-aria", "p-other").person_id == "p-other"
    assert remote.rows["acct-aria"].person_id == "p-other"
    disabled = mirror.disable("acct-aria")
    assert disabled.disabled_at == "2026-12-15T12:02:00+00:00"
    assert remote.rows["acct-aria"].status == "disabled"
    enabled = mirror.enable("acct-aria")
    assert enabled.is_active
    assert remote.rows["acct-aria"].status == "active"
    with pytest.raises(NotFound, match="acct-missing"):
        mirror.disable("acct-missing")


def test_link_creates_the_mirror_for_a_remote_only_account(store: LiveStore) -> None:
    remote = _RemoteFake([_remote_account("acct-aria", "aria@example.com")])
    mirror = AccountMirror(store, remote)
    linked = mirror.link("acct-aria", "p-aria")
    assert linked.account_id == "acct-aria" and linked.person_id == "p-aria"
    assert remote.rows["acct-aria"].person_id == "p-aria"
