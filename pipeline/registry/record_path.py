"""record_path."""

from __future__ import annotations

from pathlib import Path

from pipeline.registry.constants import BATCH_ID
from pipeline.registry.registry_error import RegistryError
from tools.loft_paths import LoftPaths


def record_path(batch_id: str, registry_dir: Path = LoftPaths.REGISTRY_DIR) -> Path:
    if not BATCH_ID.match(batch_id):
        raise RegistryError(f"invalid batch id: {batch_id!r}")
    return registry_dir / f"{batch_id}.json"
