"""read_record."""

from __future__ import annotations

import json

from pipeline.batch_record import BatchRecord
from pipeline.registry.registry_error import RegistryError
from pipeline.store import PipelineStore
from tools.store import StoreError


def read_record(name: str, store: PipelineStore) -> BatchRecord:
    """The record a registry file holds; an unreadable file is a RegistryError,
    never a half-read record."""
    try:
        return BatchRecord.from_dict(json.loads(store.read_latest(name)))
    except (StoreError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise RegistryError(f"registry record {name} is unreadable: {exc}") from exc
