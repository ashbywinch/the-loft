"""MergeNote."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass


@dataclass(frozen=True)
class MergeNote:
    """A merge event's facts beyond the record: the survivor and the actor."""

    merged_into: str
    by: str

    def to_dict(self) -> dict[str, str]:
        return {"merged_into": self.merged_into, "by": self.by}
