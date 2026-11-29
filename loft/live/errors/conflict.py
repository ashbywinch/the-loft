"""Conflict."""

from __future__ import annotations

from loft.live.errors.live_error import LiveError


class Conflict(LiveError):  # noqa: N818 — the TECHSPEC names this error
    """A uniqueness or append-only rule refused the change."""
