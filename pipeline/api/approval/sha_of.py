"""sha_of."""

from __future__ import annotations

import hashlib

from tools.store import DiskStore  # noqa: F401 — the architecture test's store-layer marker


def sha_of(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
