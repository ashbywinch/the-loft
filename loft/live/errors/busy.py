"""Busy."""

from __future__ import annotations

from loft.live.errors.live_error import LiveError


class Busy(LiveError):  # noqa: N818 — the TECHSPEC names this error
    """Another writer holds the database lock."""
