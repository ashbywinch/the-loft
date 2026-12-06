"""Publish a staging tree into the live tree, writing only what changed.

The nightly export writes a fresh staging tree, verifies it, then calls this
sync. An unchanged file is not rewritten (the caller normally skips the whole
export when the content identity matches, but a content change usually touches
only a few files). Files are written atomically; the manifests are written last,
so a reader never sees a half-updated archive.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from tools.atomic import atomic_write


@dataclass(frozen=True)
class TreeSyncReport:
    """The files a sync wrote and removed."""

    written: tuple[str, ...]
    removed: tuple[str, ...]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _files(root: Path) -> set[str]:
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}


def sync_tree(staging: Path, live: Path) -> TreeSyncReport:
    """Make *live* match *staging*, writing and removing only the differences."""
    manifests = ("manifest.json", "manifest.sha256", "db-manifest.json")
    live.mkdir(parents=True, exist_ok=True)
    staged = _files(staging)
    order = sorted(staged, key=lambda name: (name in manifests, name))
    written: list[str] = []
    for name in order:
        source = staging / name
        target = live / name
        if target.is_file() and _sha(target) == _sha(source):
            continue
        atomic_write(target, source.read_bytes())
        written.append(name)
    removed: list[str] = []
    for name in sorted(_files(live) - staged):
        (live / name).unlink()
        removed.append(name)
    return TreeSyncReport(written=tuple(written), removed=tuple(removed))
