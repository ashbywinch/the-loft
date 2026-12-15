"""The session cookie's attributes: HttpOnly, Secure, SameSite=Strict."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SessionCookieOptions:
    """The cookie attributes set on every session-minting response."""

    max_age: int
    httponly: bool = True
    samesite: str = "strict"
    secure: bool = True
    path: str = "/"

    def to_dict(self) -> dict[str, Any]:
        """The keyword arguments FastAPI's `set_cookie` takes."""
        return {
            "max_age": self.max_age,
            "httponly": self.httponly,
            "samesite": self.samesite,
            "secure": self.secure,
            "path": self.path,
        }
