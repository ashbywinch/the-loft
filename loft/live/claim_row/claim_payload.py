"""ClaimPayload — the claim event's wire: the whole row state."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from loft.live.claim_row.claim_state import ClaimState


@dataclass(frozen=True)
class ClaimPayload:
    """The claim's state as one event carries it.

    The queue's writes are open, resolve and reopen; each event carries the
    whole claim, so a rebuild replays the row without re-deriving it."""

    claim: ClaimState

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ClaimPayload:
        claim = raw["claim"]
        return cls(
            ClaimState(
                claim_id=str(claim["claim_id"]),
                origin_kind=str(claim["origin_kind"]),
                origin_id=str(claim["origin_id"]),
                subject_kind=str(claim.get("subject_kind") or ""),
                subject_id=str(claim.get("subject_id") or ""),
                phase=str(claim["phase"]),
                state=str(claim["state"]),
                evidence_sha=str(claim.get("evidence_sha") or ""),
            )
        )

    def to_dict(self) -> dict[str, Any]:
        return {"claim": self.claim.to_dict()}

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
