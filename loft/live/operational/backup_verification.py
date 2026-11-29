"""BackupVerification."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BackupVerification:
    """The backup's restore check: findings and the restored counts."""

    findings: tuple[str, ...]
    counts: dict[str, int]

    @property
    def ok(self) -> bool:
        return not self.findings
