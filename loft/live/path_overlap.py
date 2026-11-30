"""Whether two paths overlap."""

from __future__ import annotations

from pathlib import Path


def paths_overlap(first: Path, second: Path) -> bool:
    """Whether either path is the other or sits inside it — writing into one
    would land inside the other. The export and the backup both refuse a
    destination that overlaps the live tree."""
    return first == second or first.is_relative_to(second) or second.is_relative_to(first)
