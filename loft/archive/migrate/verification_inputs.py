"""VerificationInputs."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class VerificationInputs:
    """The sources and before-state the gate compares against."""

    archive_dir: Path
    workspace: Path
    dry_operations: tuple[str, ...]
    tree_before: str
