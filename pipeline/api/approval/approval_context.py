"""ApprovalContext."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tools.archive import Archive
from tools.loft_paths import LoftPaths
from tools.store import DiskStore  # noqa: F401 — the architecture test's store-layer marker


@dataclass(frozen=True)
class ApprovalContext:
    """Where an approval is written: the archive and the batch's own trees."""

    archive: Archive
    work_dir: Path = LoftPaths.WORK_DIR
    registry_dir: Path = LoftPaths.REGISTRY_DIR
