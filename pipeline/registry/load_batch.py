"""load_batch."""

from __future__ import annotations

from pathlib import Path

from pipeline.batch_record import BatchRecord
from pipeline.registry.read_record import read_record
from pipeline.registry.registry_error import RegistryError
from pipeline.store import PipelineStore
from tools.loft_paths import LoftPaths


def load_batch(batch_id: str, registry_dir: Path = LoftPaths.REGISTRY_DIR) -> BatchRecord:
    name = f"{batch_id}.json"
    store = PipelineStore(registry_dir)
    if not store.exists(name):
        raise RegistryError(f"no registry record for batch {batch_id!r} — adopt it first")
    return read_record(name, store)
