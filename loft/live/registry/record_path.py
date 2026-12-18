"""record_path."""

from __future__ import annotations

import re
from pathlib import Path

from loft.live.registry.registry_error import RegistryError
from loft.records.loft_paths import LoftPaths

_BATCH_ID = re.compile(r"^[A-Za-z0-9-]+$")


def record_path(batch_id: str, registry_dir: Path = LoftPaths.REGISTRY_DIR) -> Path:
    if not _BATCH_ID.match(batch_id):
        raise RegistryError(f"invalid batch id: {batch_id!r}")
    return registry_dir / f"{batch_id}.json"
