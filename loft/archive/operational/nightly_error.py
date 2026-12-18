"""The nightly job could not verify what it wrote."""

from __future__ import annotations

from loft.live.errors import LiveError


class NightlyError(LiveError):
    """A nightly stage failed its own verification; nothing is marked verified."""
