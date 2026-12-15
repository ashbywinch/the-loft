"""One account in the LAN mirror: the invited login and its person."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar


@dataclass(frozen=True)
class Account:
    """An account mirror row: the login email, the person it belongs to, its
    role and when it was invited or disabled."""

    ROLES: ClassVar[tuple[str, ...]] = ("owner", "curator", "viewer")

    account_id: str
    person_id: str
    email: str
    role: str
    created_at: str
    disabled_at: str | None = None

    def __post_init__(self) -> None:
        if not self.account_id.strip():
            raise ValueError("an account needs an id")
        if not self.person_id.strip():
            raise ValueError("an account needs a person")
        if "@" not in self.email or not self.email.strip():
            raise ValueError(f"an account needs an email: {self.email!r}")
        object.__setattr__(self, "email", self.email.strip().casefold())
        if self.role not in Account.ROLES:
            raise ValueError(f"unknown account role: {self.role!r}")

    @property
    def is_active(self) -> bool:
        """Whether the account may use the LAN surface: present and not
        disabled."""
        return self.disabled_at is None

    def to_dict(self) -> dict[str, Any]:
        return {
            "account_id": self.account_id,
            "person_id": self.person_id,
            "email": self.email,
            "role": self.role,
            "created_at": self.created_at,
            "disabled_at": self.disabled_at,
        }

    @classmethod
    def from_row(cls, row: Any) -> Account:
        """The account a mirror row states."""
        return cls(
            account_id=str(row["account_id"]),
            person_id=str(row["person_id"]),
            email=str(row["email"]),
            role=str(row["role"]),
            created_at=str(row["created_at"]),
            disabled_at=None if row["disabled_at"] is None else str(row["disabled_at"]),
        )
