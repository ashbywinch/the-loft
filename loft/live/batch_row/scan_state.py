"""ScanState: one page image the adoption registered."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from loft.live.batch_row.batch_state import BatchState
from loft.live.batch_row.page_id_of import page_id_of


@dataclass(frozen=True)
class ScanState:
    """One page image the adoption registered."""

    scan_id: str
    batch_id: str
    page_id: str
    sha256: str
    path: str
    ordinal: int
    created_at: str

    @classmethod
    def of(cls, batch: BatchState, page: str, sha: str, ordinal: int) -> ScanState:
        """The scan a batch registers for one page image."""
        page_id = page_id_of(batch.batch_id, page)
        return cls(
            scan_id=page_id,
            batch_id=batch.batch_id,
            page_id=page_id,
            sha256=sha,
            path=str(Path(batch.path) / page),
            ordinal=ordinal,
            created_at=batch.arrived_at,
        )

    def to_dict(self) -> dict[str, Any]:
        """The scan as the event payload's wire record."""
        return {
            "scan_id": self.scan_id,
            "batch_id": self.batch_id,
            "page_id": self.page_id,
            "sha256": self.sha256,
            "path": self.path,
            "ordinal": self.ordinal,
            "created_at": self.created_at,
        }
