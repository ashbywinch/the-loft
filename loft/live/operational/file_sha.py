"""file_sha."""

from __future__ import annotations

import hashlib
from pathlib import Path


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
