"""One HTTP response from the Worker's internal account surface."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RemoteResponse:
    """The status and raw body an injected transport returned."""

    status: int
    body: bytes
