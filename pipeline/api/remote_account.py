"""One D1 account record as the Worker exposes it through /internal/accounts."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

EMAIL_RE = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _optional_text(value: Any) -> str | None:
    return None if value is None else str(value)


@dataclass(frozen=True)
class RemoteAccount:
    """An allowlist row: the invited email, Google subject and linked person."""

    ROLES: ClassVar[tuple[str, ...]] = ("owner", "curator", "viewer")
    STATUSES: ClassVar[tuple[str, ...]] = ("invited", "active", "disabled")

    account_id: str
    email: str
    subject: str | None
    person_id: str | None
    role: str
    status: str
    invited_at: str
    activated_at: str | None
    last_seen_at: str | None
    updated_at: str

    def __post_init__(self) -> None:
        if not self.account_id.strip():
            raise ValueError("a remote account needs an id")
        email = self.email.strip().casefold()
        if not EMAIL_RE.fullmatch(email):
            raise ValueError(f"invalid remote account email: {self.email!r}")
        object.__setattr__(self, "email", email)
        if self.role not in RemoteAccount.ROLES:
            raise ValueError(f"unknown remote account role: {self.role!r}")
        if self.status not in RemoteAccount.STATUSES:
            raise ValueError(f"unknown remote account status: {self.status!r}")
        if not self.invited_at.strip() or not self.updated_at.strip():
            raise ValueError(f"remote account {self.account_id} is missing its timestamps")

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> RemoteAccount:
        """The remote account a Worker JSON record states."""
        return cls(
            account_id=str(raw.get("account_id", "")),
            email=str(raw.get("email", "")),
            subject=_optional_text(raw.get("subject")),
            person_id=_optional_text(raw.get("person_id")),
            role=str(raw.get("role", "")),
            status=str(raw.get("status", "")),
            invited_at=str(raw.get("invited_at", "")),
            activated_at=_optional_text(raw.get("activated_at")),
            last_seen_at=_optional_text(raw.get("last_seen_at")),
            updated_at=str(raw.get("updated_at", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "email": self.email,
            "subject": self.subject,
            "person_id": self.person_id,
            "role": self.role,
            "status": self.status,
            "invited_at": self.invited_at,
            "activated_at": self.activated_at,
            "last_seen_at": self.last_seen_at,
            "updated_at": self.updated_at,
        }
