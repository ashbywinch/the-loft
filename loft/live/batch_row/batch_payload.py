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

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> BatchPayload:
        """The batch and scans an event carries."""
        batch = raw["batch"]
        return cls(
            batch=BatchState(
                batch_id=str(batch["batch_id"]),
                label=str(batch.get("label") or ""),
                source=str(batch.get("source") or ""),
                path=str(batch["path"]),
                status=str(batch["status"]),
                arrived_at=str(batch.get("arrived_at") or ""),
                started_at=str(batch.get("started_at") or ""),
                started_pid=int(batch.get("started_pid") or 0),
                started_host=str(batch.get("started_host") or ""),
                fingerprint=[str(value) for value in batch.get("fingerprint") or []],
                content_changed=bool(batch.get("content_changed")),
            ),
            scans=tuple(
                ScanState(
                    scan_id=str(entry["scan_id"]),
                    batch_id=str(entry["batch_id"]),
                    page_id=str(entry["page_id"]),
                    sha256=str(entry["sha256"]),
                    path=str(entry["path"]),
                    ordinal=int(entry["ordinal"]),
                    created_at=str(entry.get("created_at") or ""),
                )
                for entry in raw.get("scans") or []
            ),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"batch": self.batch.to_dict(), "scans": [scan.to_dict() for scan in self.scans]}
