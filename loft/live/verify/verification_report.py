"""VerificationReport."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VerificationReport:
    """What the gate found and the counts it compared."""

    findings: tuple[str, ...]
    counts: dict[str, int]
    digest_before: str
    digest_after: str

    @property
    def ok(self) -> bool:
        return not self.findings
