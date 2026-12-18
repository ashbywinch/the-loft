"""What the restore drill checked."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DrillReport:
    """The retained backups the drill restored and what it found."""

    restored: tuple[Path, ...]
    findings: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.findings
