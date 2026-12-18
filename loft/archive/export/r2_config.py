"""The R2 store's connection configuration."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class R2Config:
    """The endpoint, bucket and access credentials for one R2 store."""

    endpoint: str
    bucket: str
    access_key: str
    secret_key: str
