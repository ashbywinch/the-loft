"""BackupReport."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class BackupReport:
    """What the backup wrote: its counts and the exported point."""

    out: Path
    counts: dict[str, int]
    files: int
    exported_through: int
