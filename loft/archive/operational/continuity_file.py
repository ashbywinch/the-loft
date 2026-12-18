"""Publish the continuity record beside the app's projection.

The static app reads `data/continuity.json`; the API boot carries the same
record. It is written after the projection, from the live database's marker.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from loft.archive.operational.last_verified import Continuity
from loft.live.atomic import atomic_write


def write_continuity(data_dir: Path, connection: Any, *, now: datetime) -> Path:
    """Write the marker as the app's `continuity.json`."""
    payload = Continuity.read(connection).wire(now)
    path = data_dir / "continuity.json"
    atomic_write(path, json.dumps(asdict(payload), indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    return path
