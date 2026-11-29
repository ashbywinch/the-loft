"""BatchPayload."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from loft.live.batch_row.batch_state import BatchState
from loft.live.batch_row.scan_state import ScanState


@dataclass(frozen=True)
class BatchPayload:
    """The batch event's payload: the record and its scans."""

    batch: BatchState
    scans: tuple[ScanState, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"batch": self.batch.to_dict(), "scans": [scan.to_dict() for scan in self.scans]}
