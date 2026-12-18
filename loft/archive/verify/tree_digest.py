"""tree_digest."""

from __future__ import annotations

import hashlib
from pathlib import Path


def tree_digest(roots: tuple[Path, ...]) -> str:
    """A stable sha over every file's relative path and bytes in the roots."""
    digest = hashlib.sha256()
    for root in roots:
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            digest.update(str(path.relative_to(root)).encode("utf-8"))
            digest.update(path.read_bytes())
    return digest.hexdigest()
