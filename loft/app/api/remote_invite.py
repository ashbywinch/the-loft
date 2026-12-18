"""The POST /internal/accounts invite body."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RemoteInvite:
    """One invite request: the email, role and optional stable account id."""

    email: str
    role: str = "curator"
    account_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """The JSON body the Worker's invite route reads."""
        payload: dict[str, Any] = {"email": self.email, "role": self.role}
        if self.account_id:
            payload["account_id"] = self.account_id
        return payload
