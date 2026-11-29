"""file_sha256."""

from __future__ import annotations

import hashlib
from pathlib import Path


def file_sha256(path: Path) -> str:
    """The sha256 of a file's bytes — the input fingerprint for stage
    markers. A stage's output is stale when its recorded input fingerprint
    no longer matches the current input (e.g. the oriented image changed
    after a rotation); the skip check compares the two instead of trusting
    marker existence alone."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()
