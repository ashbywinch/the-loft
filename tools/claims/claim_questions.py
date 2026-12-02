"""The three questions one claim's phases ask — the walk's copy, in one
value, so a surface renders the model's wording instead of re-wording it.

Only the current phase's question is asked (`Claim.next_question()`); the
record carries all three because the wire hands a surface the whole walk at
once (the identity question now, the disposition after the answer).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ClaimQuestions:
    """A claim's identity, disposition and population questions."""

    identity: str
    disposition: str
    population: str

    def to_dict(self) -> dict[str, Any]:
        """The questions as the wire record the surface reads."""
        return {
            "identity": self.identity,
            "disposition": self.disposition,
            "population": self.population,
        }
