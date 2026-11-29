"""BackupError."""

from __future__ import annotations

from loft.live.errors import LiveError


class BackupError(LiveError):
    """The operational backup cannot be written to this path or is corrupt."""
