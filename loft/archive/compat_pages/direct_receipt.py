"""DirectReceipt."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class DirectReceipt:
    """A direct read's completion marker: the page and its text length.

    The old writer also carried the model's answer (cost evidence) in this
    file; the database keeps the reading, and the marker's only reader checks
    that the stage finished."""

    page: str
    chars: int

    def to_dict(self) -> dict[str, Any]:
        return {"page": self.page, "chars": self.chars}
