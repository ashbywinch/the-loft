"""The identity records' closed status vocabulary.

One module, because the record model and the theme both read it and
`loft/records/records.py` imports the theme (the identity table holds themes)."""

from __future__ import annotations

from typing import Literal

RECORD_STATUSES = frozenset({"confirmed", "proposed", "estimated", "rejected"})
RecordStatus = Literal["confirmed", "proposed", "estimated", "rejected"]
