"""The registry seam — every component reads and updates batch records here,
never directly (TECHSPEC §16.13). Owns the record path and the shared
error type, so no component imports another's internals."""

from __future__ import annotations

from pipeline.registry.list_batches import list_batches
from pipeline.registry.load_batch import load_batch
from pipeline.registry.read_record import read_record
from pipeline.registry.record_path import record_path
from pipeline.registry.registry_error import RegistryError
from pipeline.registry.set_status import set_status

__all__ = ["list_batches", "load_batch", "read_record", "record_path", "RegistryError", "set_status"]
