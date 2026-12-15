"""The LAN accounts mirror — the invite list the service authorises against.

TECHSPEC/05 §18.4 and §18.13: auth state is not a projection. The accounts
mirror is a direct table the operator writes with `loft account`; an account
names the login email and the person it resolves to, and disabling it refuses
the account at once.
"""

from __future__ import annotations

import sqlite3
import threading
import uuid
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, datetime

from loft.live.account_row import Account
from loft.live.errors import Conflict, NotFound
from loft.live.tables import AccountsTable, PeopleTable


class Accounts:
    """The account mirror: invite, link, disable, and look up by email."""

    def __init__(self, connection: sqlite3.Connection, lock: threading.RLock | None = None) -> None:
        self.connection: sqlite3.Connection = connection
        self.table: AccountsTable = AccountsTable(connection)
        self.lock: threading.RLock | None = lock

    def _guard(self) -> threading.RLock | nullcontext[None]:
        return self.lock if self.lock is not None else nullcontext()

    def all(self) -> tuple[Account, ...]:
        """Every mirrored account, by email."""
        rows = sorted(self.table.all(), key=lambda row: str(row["email"]))
        return tuple(Account.from_row(row) for row in rows)

    def get(self, account_id: str) -> Account | None:
        row = self.table.select(account_id)
        return None if row is None else Account.from_row(row)

    def require(self, account_id: str) -> Account:
        account = self.get(account_id)
        if account is None:
            raise NotFound(f"no account {account_id}")
        return account

    def for_email(self, email: str) -> Account | None:
        """The account holding the folded email, or None."""
        row = self.table.for_email(email.strip().casefold())
        return None if row is None else Account.from_row(row)

    def invite(
        self,
        email: str,
        person_id: str,
        *,
        role: str = "curator",
        account_id: str | None = None,
        created_at: str | None = None,
    ) -> Account:
        """Mirror an invited account: its email and the person it resolves to."""
        with self._guard():
            if PeopleTable(self.connection).select(person_id) is None:
                raise NotFound(f"no person {person_id}")
            if self.for_email(email) is not None:
                raise Conflict(f"an account already exists for {email}")
            account_id = account_id or f"acct-{uuid.uuid4().hex}"
            if self.get(account_id) is not None:
                raise Conflict(f"account {account_id} already exists")
            account = Account(
                account_id=account_id,
                person_id=person_id,
                email=email,
                role=role,
                created_at=created_at or datetime.now(UTC).isoformat(),
            )
            self._write(account)
            return account

    def link_person(self, account_id: str, person_id: str) -> Account:
        """Point an account at a person; a missing person is refused."""
        with self._guard():
            if PeopleTable(self.connection).select(person_id) is None:
                raise NotFound(f"no person {person_id}")
            current = self.require(account_id)
            updated = replace(current, person_id=person_id)
            self._write(updated)
            return updated

    def mirror(self, account: Account) -> Account:
        """Write the local mirror row for a D1 account — the sync's copy of
        the allowlist; the person must exist and the email may not belong to
        another account."""
        with self._guard():
            if PeopleTable(self.connection).select(account.person_id) is None:
                raise NotFound(f"no person {account.person_id}")
            current = self.get(account.account_id)
            if current is not None and current.email != account.email:
                raise Conflict(f"account {account.account_id} already holds {current.email}, not {account.email}")
            existing = self.for_email(account.email)
            if existing is not None and existing.account_id != account.account_id:
                raise Conflict(f"an account already exists for {account.email}")
            self._write(account)
            return account

    def disable(self, account_id: str, *, at: str | None = None) -> Account:
        """Refuse an account from now on; an already-disabled account is a
        no-op."""
        with self._guard():
            current = self.require(account_id)
            if current.disabled_at is not None:
                return current
            updated = replace(current, disabled_at=at or datetime.now(UTC).isoformat())
            self._write(updated)
            return updated

    def enable(self, account_id: str) -> Account:
        """Lift an account's disable; an active account is a no-op."""
        with self._guard():
            current = self.require(account_id)
            if current.disabled_at is None:
                return current
            updated = replace(current, disabled_at=None)
            self._write(updated)
            return updated

    def _write(self, account: Account) -> None:
        self.table.replace(
            (
                account.account_id,
                account.person_id,
                account.email,
                account.role,
                account.created_at,
                account.disabled_at,
            )
        )
