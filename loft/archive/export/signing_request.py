"""The one request a SigV4 signer signs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class SigningRequest:
    """The method, URI, query, payload and extra headers of one signature."""

    method: str
    host: str
    path: str
    query: dict[str, str]
    payload: bytes
    now: datetime
    extra: dict[str, str] | None = None
