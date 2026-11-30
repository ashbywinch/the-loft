"""The routes' plain acknowledgement.

A write that has nothing else to say answers with ``ok`` alone.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class OkAnswer:
    """A successful route answer with no further fields."""

    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        """The answer as its wire record."""
        return {"ok": self.ok}
