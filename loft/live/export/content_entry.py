"""ContentEntry."""

from __future__ import annotations

from typing import NamedTuple


class ContentEntry(NamedTuple):
    """One content kind's publication value: the file name, or ``pending``."""

    kind: str
    value: str
