"""canonical_event."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from loft.live.event.event_columns import EventColumns


def canonical_event(record: Mapping[str, Any]) -> str:
    """The canonical JSON the hash is taken over — sorted keys, no spaces."""
    return json.dumps(
        {column: record[column] for column in EventColumns.COLUMNS},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
