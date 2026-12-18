"""The server-side session store: short-lived sessions that can be revoked.

The cookie carries only a signed session id; this store is the authority, so
a sign-out or an expiry refuses the cookie at once (TECHSPEC/00
§Authentication).
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable

from loft.app.api.server_session import ServerSession
from loft.app.api.session_user import SessionUser


class SessionStore:
    """The live sessions, by session id, bounded by their expiry."""

    TOKEN_BYTES = 32

    def __init__(self, *, ttl_seconds: float, clock: Callable[[], float] = time.time) -> None:
        self.ttl_seconds: float = ttl_seconds
        self.clock: Callable[[], float] = clock
        self._lock: threading.RLock = threading.RLock()
        self._sessions: dict[str, ServerSession] = {}

    def start(self, user: SessionUser) -> str:
        """Mint a new session for the verified identity; returns its id."""
        now = self.clock()
        session_id = secrets.token_urlsafe(SessionStore.TOKEN_BYTES)
        csrf_token = secrets.token_urlsafe(SessionStore.TOKEN_BYTES)
        with self._lock:
            self._prune(now)
            self._sessions[session_id] = ServerSession(
                session_id=session_id,
                user=user,
                created_at=now,
                expires_at=now + self.ttl_seconds,
                csrf_token=csrf_token,
            )
            return session_id

    def session(self, session_id: str) -> ServerSession | None:
        """The active session with this id, or None when unknown, expired or
        revoked."""
        now = self.clock()
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return None
            if not session.is_active(now):
                self._sessions.pop(session_id, None)
                return None
            return session

    def user(self, session_id: str) -> SessionUser | None:
        """The identity behind an active session, or None when it is unknown,
        expired or revoked."""
        session = self.session(session_id)
        return None if session is None else session.user

    def revoke(self, session_id: str) -> bool:
        """Drop a session at once; returns whether it was live."""
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    def revoke_email(self, email: str) -> int:
        """Drop every session belonging to one account; returns the count."""
        folded = email.strip().casefold()
        with self._lock:
            doomed = [sid for sid, session in self._sessions.items() if session.user.email == folded]
            for sid in doomed:
                self._sessions.pop(sid, None)
            return len(doomed)

    def prune(self) -> int:
        """Drop every expired session; returns how many were dropped."""
        with self._lock:
            return self._prune(self.clock())

    def _prune(self, now: float) -> int:
        doomed = [sid for sid, session in self._sessions.items() if not session.is_active(now)]
        for sid in doomed:
            self._sessions.pop(sid, None)
        return len(doomed)
