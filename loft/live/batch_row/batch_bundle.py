"""BatchBundle."""

from __future__ import annotations

from dataclasses import dataclass

from loft.live.batch_row.batch_state import BatchState
from loft.live.batch_row.scan_state import ScanState


@dataclass(frozen=True)
class BatchBundle:
    """The batch row and its scans."""

    batch: BatchState
    scans: tuple[ScanState, ...]
