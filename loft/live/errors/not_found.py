"""NotFound."""

from __future__ import annotations

from loft.live.errors.live_error import LiveError


class NotFound(LiveError):  # noqa: N818 — the TECHSPEC names this error
    """The requested record does not exist."""
