"""The bearer token the daemon presents on the service's internal routes."""

from __future__ import annotations

import hmac
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True)
class ServiceToken:
    """The configured service bearer token; empty means internal routes are
    closed."""

    ENV_VAR: ClassVar[str] = "THE_LOFT_SERVICE_TOKEN"

    token: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> ServiceToken:
        source = os.environ if env is None else env
        return cls(token=source.get(cls.ENV_VAR, "").strip())

    @property
    def configured(self) -> bool:
        """Whether an operator configured a token."""
        return bool(self.token)

    def authorizes(self, header: str | None) -> bool:
        """Whether an `Authorization` header carries the bearer token."""
        if not self.token or not header:
            return False
        scheme, _, credential = header.partition(" ")
        if scheme.lower() != "bearer":
            return False
        return hmac.compare_digest(credential.strip(), self.token)
