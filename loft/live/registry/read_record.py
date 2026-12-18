"""read_record."""

from __future__ import annotations

import json

from loft.live.file_store import StoreError
from loft.live.pipeline_store import PipelineStore
from loft.live.registry.registry_error import RegistryError
from loft.records.batch_record import BatchRecord


def read_record(name: str, store: PipelineStore) -> BatchRecord:
    """The record a registry file holds; an unreadable file is a RegistryError,
    never a half-read record."""
    try:
        return BatchRecord.from_dict(json.loads(store.read_latest(name)))
    except (StoreError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise RegistryError(f"registry record {name} is unreadable: {exc}") from exc
