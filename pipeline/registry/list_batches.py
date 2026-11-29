"""list_batches."""

from __future__ import annotations

from pathlib import Path

from pipeline.batch_record import BatchRecord
from pipeline.registry.read_record import read_record
from pipeline.store import VERSION_SUFFIX, PipelineStore
from tools.loft_paths import LoftPaths


def list_batches(registry_dir: Path = LoftPaths.REGISTRY_DIR) -> list[BatchRecord]:
    """Every batch record, newest first — the review surface's batch list."""
    store = PipelineStore(registry_dir)
    batches = []
    for path in sorted(registry_dir.glob("*.json")):
        name = path.name
        # Skip PipelineStore versioned copies (N >= 2) if the base exists
        m = VERSION_SUFFIX.search(name)
        if m and int(m.group(1)) >= 2:
            base = name[: m.start()] + ".json"
            if store.exists(base):
                continue
        batches.append(read_record(name, store))
    return sorted(batches, key=lambda batch: batch.arrived_at, reverse=True)
