"""ExportReport."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from loft.archive.export.counts import Counts


@dataclass(frozen=True)
class ExportReport:
    """What the export wrote and the counts a reader sees."""

    out: Path
    counts: Counts
    files: int
