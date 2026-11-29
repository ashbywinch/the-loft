"""The batches collection — the registry record and its scans.

TECHSPEC/08 §19.4: `store.batches` reads the adoption state; `change.batches`
writes it inside the change. The registry record is the source; the scans are
its pages map, in the record's order."""

from __future__ import annotations

from loft.live.batches.batch_from_payload import batch_from_payload
from loft.live.batches.batch_payload import batch_payload
from loft.live.batches.batches import Batches

__all__ = ["Batches", "batch_payload", "batch_from_payload"]
