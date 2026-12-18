"""ApprovalContext."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from loft.archive.archive import Archive
from loft.live.file_store import DiskStore  # noqa: F401 — the architecture test's store-layer marker
from loft.records.loft_paths import LoftPaths


@dataclass(frozen=True)
class ApprovalContext:
    """Where an approval is written: the archive and the batch's own trees."""

    archive: Archive
    work_dir: Path = LoftPaths.WORK_DIR
    registry_dir: Path = LoftPaths.REGISTRY_DIR
