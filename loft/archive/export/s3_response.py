"""One response from the object store's HTTP transport."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class S3Response:
    """The status and body an object-store request returned."""

    status: int
    body: bytes
