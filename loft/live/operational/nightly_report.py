"""What one nightly run did."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class NightlyReport:
    """One nightly run's content point, what it wrote, and what it retained."""

    content_id: str
    exported_through: int
    human_written: bool
    human_changed: tuple[str, ...]
    backup_written: bool
    nightly: Path
    monthly: Path | None
    retained_nightly: tuple[Path, ...]
    retained_monthly: tuple[Path, ...]
    last_verified_export_at: str

    @property
    def changed(self) -> bool:
        """Whether this run wrote a new human archive or a new backup."""
        return self.human_written or self.backup_written
