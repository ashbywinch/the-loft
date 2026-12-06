"""Retention for the nightly backup set.

The set is deliberately small: one nightly (the latest distinct archive) and
two monthly snapshots. "Distinct" is the content identity, not the date: a run
that finds the same archive as the last verified copy does not count and does
not create a new directory.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RetainedBackup:
    """One retained backup directory and the archive it holds."""

    path: Path
    label: str
    content_id: str
    exported_through: int


def _retained(path: Path) -> RetainedBackup | None:
    manifest = path / "db-manifest.json"
    if not manifest.is_file():
        return None
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    content_id = str(data.get("content_id") or "")
    if not content_id:
        return None
    exported = data.get("exported_through")
    if not isinstance(exported, int) or exported < 0:
        return None
    return RetainedBackup(
        path=path,
        label=path.name,
        content_id=content_id,
        exported_through=exported,
    )


def backups(root: Path) -> tuple[RetainedBackup, ...]:
    """Every complete backup under *root*, newest label first."""
    if not root.is_dir():
        return ()
    found: list[RetainedBackup] = []
    for path in sorted(root.iterdir(), key=lambda entry: entry.name, reverse=True):
        if not path.is_dir():
            continue
        retained = _retained(path)
        if retained is not None:
            found.append(retained)
    return tuple(found)


def latest(root: Path) -> RetainedBackup | None:
    """The newest complete backup, or None."""
    found = backups(root)
    return found[0] if found else None


def distinct(found: tuple[RetainedBackup, ...]) -> tuple[RetainedBackup, ...]:
    """The backups with a content identity not already seen, newest first."""
    seen: set[str] = set()
    kept: list[RetainedBackup] = []
    for backup in found:
        if backup.content_id in seen:
            continue
        seen.add(backup.content_id)
        kept.append(backup)
    return tuple(kept)


def prune_nightly(root: Path, keep: Path) -> tuple[RetainedBackup, ...]:
    """Keep only the current nightly; remove every other complete nightly.

    If *keep* is not itself a readable backup, nothing is removed."""
    if _retained(keep) is None:
        return ()
    removed: list[RetainedBackup] = []
    for backup in backups(root):
        if backup.path == keep:
            continue
        shutil.rmtree(backup.path)
        removed.append(backup)
    return tuple(removed)


def promote_monthly(source: Path, root: Path, label: str) -> Path | None:
    """Copy a verified nightly into the month's monthly slot, atomically.

    A month keeps its first snapshot; a later run in the same month does not
    overwrite it. The caller checks the content identity against the last
    monthly first, so an unchanged archive never creates a new monthly."""
    target = root / label
    if target.exists():
        return None
    root.mkdir(parents=True, exist_ok=True)
    temporary = root / f".{label}.{os.urandom(4).hex()}.tmp"
    try:
        shutil.copytree(source, temporary)
        os.replace(temporary, target)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return target


def prune_monthly(root: Path, *, keep: int = 2) -> tuple[RetainedBackup, ...]:
    """Keep the newest *keep* months with distinct archive content.

    If no complete backup is readable, nothing is removed."""
    if keep < 1:
        return ()
    found = backups(root)
    if not found:
        return ()
    retained = distinct(found)
    keep_paths = {backup.path for backup in retained[:keep]}
    removed: list[RetainedBackup] = []
    for backup in found:
        if backup.path in keep_paths:
            continue
        shutil.rmtree(backup.path)
        removed.append(backup)
    return tuple(removed)
