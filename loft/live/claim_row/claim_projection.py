"""ClaimProjection — the claim rows' reader and unversioned writer."""

from __future__ import annotations

import sqlite3

from loft.live.claim_row.claim_state import ClaimState
from loft.live.projection import Projection
from loft.live.tables import ClaimsTable


class ClaimProjection(Projection[ClaimState, ClaimsTable]):
    """One connection's claim rows: the queue read and the row write."""

    TABLE_CLASS = ClaimsTable

    def get(self, claim_id: str) -> ClaimState | None:
        row = self.table.select(claim_id)
        return None if row is None else self._claim(row)

    def rows(self) -> tuple[ClaimState, ...]:
        return tuple(self._claim(row) for row in self.table.rows())

    def open(self) -> tuple[ClaimState, ...]:
        return tuple(self._claim(row) for row in self.table.open_claims())

    def for_origin(self, origin_kind: str, origin_id: str) -> tuple[ClaimState, ...]:
        return tuple(self._claim(row) for row in self.table.for_origin(origin_kind, origin_id))

    def write(self, claim: ClaimState, event_seq: int) -> None:
        """Write the claim's row — a claim has no version; its event is the state."""
        self.table.replace(
            (
                claim.claim_id,
                claim.origin_kind,
                claim.origin_id,
                claim.subject_kind,
                claim.subject_id,
                claim.phase,
                claim.state,
                claim.evidence_sha,
                event_seq,
            )
        )

    @staticmethod
    def _claim(row: sqlite3.Row) -> ClaimState:
        return ClaimState(
            claim_id=row["claim_id"],
            origin_kind=row["origin_kind"],
            origin_id=row["origin_id"],
            subject_kind=row["subject_kind"],
            subject_id=row["subject_id"],
            phase=row["phase"],
            state=row["state"],
            evidence_sha=row["evidence_sha"],
            event_seq=row["event_seq"],
        )
