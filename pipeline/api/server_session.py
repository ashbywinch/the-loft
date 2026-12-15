"""One server-side LAN session: the cookie's id and the identity behind it."""

from __future__ import annotations

from dataclasses import dataclass

from pipeline.api.session_user import SessionUser


@dataclass(frozen=True)
class ServerSession:
    """A live session the service can look up and revoke."""

    session_id: str
    user: SessionUser
    created_at: float
    expires_at: float
    csrf_token: str

    def is_active(self, now: float) -> bool:
        """Whether the session may still be used at `now`."""
        return now < self.expires_at
