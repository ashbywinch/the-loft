"""The batch projection — a registry record and the scans it adopted.

TECHSPEC/05 §18.4: `batches` is the adoption's state and `scans` the page
images it registered. The registry record is the source; the scans derive from
its pages map, in the record's own order."""

from __future__ import annotations

from loft.live.batch_row.batch_bundle import BatchBundle
from loft.live.batch_row.batch_payload import BatchPayload
from loft.live.batch_row.batch_projection import BatchProjection
from loft.live.batch_row.batch_row import BatchRow
from loft.live.batch_row.batch_state import BatchState
from loft.live.batch_row.page_id_of import page_id_of
from loft.live.batch_row.scan_state import ScanState

__all__ = ["BatchState", "ScanState", "BatchPayload", "BatchBundle", "BatchRow", "BatchProjection", "page_id_of"]
