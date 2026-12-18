"""set_status."""

from __future__ import annotations

import json
from pathlib import Path

from loft.live.pipeline_store import PipelineStore
from loft.live.registry.load_batch import load_batch
from loft.records.batch_record import BatchRecord
from loft.records.loft_paths import LoftPaths


def set_status(batch_id: str, status: str, registry_dir: Path = LoftPaths.REGISTRY_DIR) -> BatchRecord:
    """Move one batch's queue state and persist it — the write path for an
    explicit requeue. The record is re-read first, so every other field
    survives; the processing stamp is cleared because no pass holds it now."""
    record = load_batch(batch_id, registry_dir)
    if record.status == status and not record.started_at:
        return record  # already in that state, and no pass to clear
    record.status = status
    record.started_at = ""
    record.started_pid = 0
    record.started_host = ""
    store = PipelineStore(registry_dir)
    store.write(f"{batch_id}.json", json.dumps(record.to_dict(), indent=1, ensure_ascii=False) + "\n")
    return record
