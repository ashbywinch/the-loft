"""The laptop's account flow: invite, link, disable and mirror the D1 allowlist."""

from __future__ import annotations

import re

from loft.app.api.remote_account import RemoteAccount
from loft.app.api.remote_accounts import RemoteAccounts, RemoteAccountsError
from loft.live.account_row import Account
from loft.live.errors import Conflict, NotFound
from loft.live.store import LiveStore
from loft.records.records import Person

_RECORD_SLUG_RE = re.compile(r"[^a-z0-9]+")


class AccountMirror:
    """The LAN's side of the account flow: the SQLite mirror follows D1."""

    def __init__(
        self,
        store: LiveStore,
        remote: RemoteAccounts | None = None,
    ) -> None:
        self.store: LiveStore = store
        self.remote: RemoteAccounts | None = remote

    def invite(
        self,
        email: str,
        person_id: str,
        *,
        role: str = "curator",
        account_id: str | None = None,
    ) -> Account:
        """Invite an account for a person — on D1 when configured, then the mirror."""
        self._require_person(person_id)
        if self.store.accounts.for_email(email) is not None:
            raise Conflict(f"an account already exists for {email}")
        if account_id and self.store.accounts.get(account_id) is not None:
            raise Conflict(f"account {account_id} already exists")
        if self.remote is not None:
            invited = self.remote.invite(email, role=role, account_id=account_id)
            linked = self.remote.link_person(invited.account_id, person_id)
            return self._mirror(linked)
        return self.store.accounts.invite(email, person_id, role=role, account_id=account_id)

    def link(self, account_id: str, person_id: str) -> Account:
        """Point an account at a person, writing the link back to D1 when configured."""
        self._require_person(person_id)
        if self.remote is None:
            if self.store.accounts.get(account_id) is None:
                raise NotFound(f"no account {account_id}")
            return self.store.accounts.link_person(account_id, person_id)
        linked = self.remote.link_person(account_id, person_id)
        return self._mirror(linked)

    def disable(self, account_id: str) -> Account:
        """Disable the account on D1 (revoking its sessions) and in the mirror."""
        if self.store.accounts.get(account_id) is None:
            raise NotFound(f"no account {account_id}")
        if self.remote is not None:
            remote = self.remote.disable(account_id)
            return self.store.accounts.disable(account_id, at=remote.updated_at)
        return self.store.accounts.disable(account_id)

    def enable(self, account_id: str) -> Account:
        """Re-enable the account on D1 and in the mirror."""
        if self.store.accounts.get(account_id) is None:
            raise NotFound(f"no account {account_id}")
        if self.remote is not None:
            self.remote.enable(account_id)
        return self.store.accounts.enable(account_id)

    def sync(self) -> tuple[Account, ...]:
        """Mirror every linked D1 account and link active accounts that await a person.

        The server's accounts list is authoritative for state. An active
        account with no person, or whose linked person no longer exists
        locally, is linked to the archive person with its email, or a
        proposed person when the cast does not hold them yet, and the link
        is written back to D1 before it is mirrored locally. Unlinked
        inactive accounts and inactive accounts whose person is missing
        locally are skipped rather than minting a person for them.
        """
        if self.remote is None:
            raise RemoteAccountsError(
                f"remote accounts are not configured — set {RemoteAccounts.URL_ENV} and {RemoteAccounts.TOKEN_ENV}"
            )
        mirrored: list[Account] = []
        for remote_account in self.remote.accounts():
            account = remote_account
            person_missing = account.person_id is not None and self.store.people.get(account.person_id) is None
            if account.person_id is None or person_missing:
                if account.status != "active":
                    continue
                person = self._person_for_email(account.email)
                person_id = person.id if person is not None else self._propose_person(account.email, account.account_id)
                account = self.remote.link_person(account.account_id, person_id)
            if account.person_id is None:
                continue
            self._require_person(account.person_id)
            existing = self.store.accounts.for_email(account.email)
            if existing is not None and existing.account_id != account.account_id:
                raise Conflict(
                    f"account email {account.email} belongs to {existing.account_id}, not {account.account_id}"
                )
            mirrored.append(self._mirror(account))
        return tuple(mirrored)

    def _mirror(self, remote_account: RemoteAccount) -> Account:
        if remote_account.person_id is None:
            raise ValueError(f"remote account {remote_account.account_id} has no linked person")
        local = Account(
            account_id=remote_account.account_id,
            person_id=remote_account.person_id,
            email=remote_account.email,
            role=remote_account.role,
            created_at=remote_account.invited_at or remote_account.updated_at,
            disabled_at=remote_account.updated_at if remote_account.status == "disabled" else None,
        )
        return self.store.accounts.mirror(local)

    def _require_person(self, person_id: str) -> Person:
        person = self.store.people.get(person_id)
        if person is None:
            raise NotFound(f"no person {person_id}")
        return person

    def _person_for_email(self, email: str) -> Person | None:
        folded = email.strip().casefold()
        for person in self.store.people.all():
            if (person.email or "").casefold() == folded:
                return person
        return None

    def _propose_person(self, email: str, account_id: str) -> str:
        folded = email.strip().casefold()
        local_part = folded.split("@", 1)[0]
        slug = _RECORD_SLUG_RE.sub("-", local_part).strip("-") or "contributor"
        base = f"p-{slug[:48].strip('-') or 'contributor'}"
        candidate = base
        suffix = 2
        while self.store.people.get(candidate) is not None:
            candidate = f"{base}-{suffix}"
            suffix += 1
        name = local_part or folded
        record = Person(id=candidate, name=name, email=folded, status="proposed")
        with self.store.change(actor="sync", note=f"propose person for remote account {account_id}") as change:
            saved = change.people.save(record)
        return saved.id
