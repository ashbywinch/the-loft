"""MergePayload."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    pass


@dataclass(frozen=True)
class MergePayload:
    """The merge event's payload: the loser's last state and the merge note."""

    person: dict[str, Any]
    merged_into: str
    by: str

    def to_dict(self) -> dict[str, Any]:
        return {"person": self.person, "merged_into": self.merged_into, "by": self.by}
