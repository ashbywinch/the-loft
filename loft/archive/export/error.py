"""ExportError."""

from __future__ import annotations

from loft.live.errors import LiveError


class ExportError(LiveError):
    """The human archive cannot be written to this path or is incomplete."""
