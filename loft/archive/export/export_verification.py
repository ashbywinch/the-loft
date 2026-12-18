"""ExportVerification."""

from __future__ import annotations

from dataclasses import dataclass

from loft.archive.export.counts import Counts


@dataclass(frozen=True)
class ExportVerification:
    """The export's self-check: findings, and the counts it compared."""

    findings: tuple[str, ...]
    counts: Counts

    @property
    def ok(self) -> bool:
        return not self.findings
