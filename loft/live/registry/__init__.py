"""The registry seam — every component reads and updates batch records here,
never directly (TECHSPEC §16.13). Owns the record path and the shared
error type, so no component imports another's internals."""

from __future__ import annotations

from loft.live.registry.list_batches import list_batches
from loft.live.registry.load_batch import load_batch
from loft.live.registry.read_record import read_record
from loft.live.registry.record_path import record_path
from loft.live.registry.registry_error import RegistryError
from loft.live.registry.set_status import set_status

__all__ = ["list_batches", "load_batch", "read_record", "record_path", "RegistryError", "set_status"]
