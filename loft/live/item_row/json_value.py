"""json_value."""

from __future__ import annotations

import json
from typing import Any


def json_value(value: Any) -> str | None:
    return None if value is None else json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
