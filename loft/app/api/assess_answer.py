"""The /api/assess answer.

The assessment's own wire under the route's ``ok``: the title, the
extractions, the facts and the questions the app reads back.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.archive.assessment import Assessment


@dataclass(frozen=True)
class AssessAnswer:
    """The assess route's answer: the assessment, and that it succeeded."""

    assessment: Assessment
    ok: bool = True

    def to_dict(self) -> dict[str, Any]:
        """The answer as its wire record — the assessment's own fields."""
        return {"ok": self.ok, **self.assessment.to_dict()}
