"""Where the loft's content lives — the one seam for paths across the pipeline.

Two zones (MULTI-DOC-IMPORT-PRD.md R1–R3, TECHSPEC §16.13):
- USER_SCAN_AREA — the user's scan folders (their org, their rules; we only
  read, and only add our own scan output folders).
- WORKSPACE — our sibling folder on the big disk, named Loft, holding the
  registry (per-batch records: labels, hashes, status), the derived work
  stages (oriented, OCR chain), the archive (confirmed knowledge) and the
  deployable projection. The user's scan folders are never written to; we
  re-attach to them by content hash.

A relocation is one edit here, never a grep across modules.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LoftPaths:
    """The four locations a pipeline process reads and writes, whole.

    They travel together (the worker's constructor, a test's scratch tree),
    so they are one value: a caller that overrides one and forgets another
    would point the work at a folder the registry does not describe."""

    # The big disk — the one machine-dependent input. Defaults to the current
    # family's mount; override with LOFT_DISK_ROOT on a machine where the
    # workspace lives elsewhere, so the data checks run there too instead of
    # silently skipping as "archive not found".
    _DISK = Path(os.environ.get("LOFT_DISK_ROOT", "/run/media/ashby/One Touch"))

    USER_SCAN_AREA = _DISK / "scans"
    WORKSPACE = _DISK / "Loft"
    REGISTRY = "registry"
    REGISTRY_DIR = WORKSPACE / REGISTRY
    WORK = "work"
    WORK_DIR = WORKSPACE / WORK
    ARCHIVE_DIR = WORKSPACE / "archive"
    HUMAN_ARCHIVE = "human-archive"
    HUMAN_ARCHIVE_DIR = WORKSPACE / HUMAN_ARCHIVE
    BACKUP = "backup"
    BACKUP_DIR = WORKSPACE / BACKUP
    NIGHTLY_STAGING = WORKSPACE / ".nightly"

    scan_area: Path = USER_SCAN_AREA
    registry_dir: Path = REGISTRY_DIR
    work_dir: Path = WORK_DIR
    archive_dir: Path = ARCHIVE_DIR
    human_archive_dir: Path = HUMAN_ARCHIVE_DIR
    backup_dir: Path = BACKUP_DIR
    nightly_staging: Path = NIGHTLY_STAGING
