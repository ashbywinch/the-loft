"""PageExportError."""

from __future__ import annotations

from loft.live.errors import LiveError


class PageExportError(LiveError):
    """The page's correction cannot be reproduced from the stored blobs."""
