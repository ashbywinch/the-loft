"""Plan."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Plan:
    """What one batch needs: the stages, and one reason line per stage."""

    batch_id: str
    stages: tuple[str, ...]
    reasons: tuple[str, ...]
