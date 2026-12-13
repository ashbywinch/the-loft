"""The merge verb — one identity record redirects to another.

Merging is an identity-family verb: a person, a place, an org or a theme can
have a duplicate. The write is the same for every kind — the loser's `merged`
event, whose payload carries the record it held and the merge note, and the
alias that redirects the loser to its survivor. What differs is only how a
collection writes its own record, so the collection passes that write in.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from loft.live.aliases import Aliases


@dataclass(frozen=True)
class MergePayload:
    """The merge event's payload: the loser's record and the merge note."""

    record: dict[str, Any]
    merged_into: str
    by: str

    def to_dict(self) -> dict[str, Any]:
        return {"record": self.record, "merged_into": self.merged_into, "by": self.by}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> MergePayload:
        """Decode a payload; a record written under the ``person`` key decodes too."""
        return cls(
            record=raw.get("record") or raw["person"],
            merged_into=str(raw["merged_into"]),
            by=str(raw["by"]),
        )


@dataclass(frozen=True)
class Merge:
    """One identity record merging into another: the loser, its survivor and
    the actor who decided it."""

    entity_kind: str
    loser: Any
    loser_id: str
    survivor_id: str
    by: str


def merge_record(aliases: Aliases, merge: Merge, write: Callable[[Any, MergePayload], int]) -> None:
    """Write the loser's `merged` event through ``write`` and its alias.

    ``write(record, payload)`` advances the loser's own row to the merge
    version and returns the event's seq; the version arithmetic and the row
    write stay with the collection that owns them.
    """
    payload = MergePayload(merge.loser.to_dict(), merge.survivor_id, merge.by)
    event_seq = write(merge.loser, payload)
    aliases.write(
        loser_kind=merge.entity_kind,
        loser_id=merge.loser_id,
        survivor_kind=merge.entity_kind,
        survivor_id=merge.survivor_id,
        event_seq=event_seq,
    )
