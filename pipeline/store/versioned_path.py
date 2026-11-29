"""versioned_path."""

from __future__ import annotations

from pipeline.path_suffix import PathSuffix


def versioned_path(path: str, version: int) -> str:
    """One versioned path in the chain: version 1 is the bare path, version
    2+ inserts ``-N`` before the suffix."""
    if version < 1:
        raise ValueError(f"version must be >= 1, got {version}")
    if version == 1:
        return path
    return PathSuffix.split(path).with_version(version)
