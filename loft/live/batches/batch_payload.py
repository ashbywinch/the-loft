"""batch_payload."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from loft.live.batch_row import BatchPayload, BatchState, ScanState

if TYPE_CHECKING:
    pass


def batch_payload(batch: BatchState, scans: tuple[ScanState, ...]) -> str:
    """The event payload: the registry record and its scans."""
    return json.dumps(
        BatchPayload(batch, scans).to_dict(),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
