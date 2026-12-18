"""The projection's date model — DateValue and date_text beside the old wire."""

from __future__ import annotations

from typing import Any

from loft.document.date_text import date_text
from loft.document.date_value import DateValue


def date_value_for(raw: Any) -> DateValue | None:
    """The DateValue an old wire date field states, or None when it has none."""
    if not isinstance(raw, dict) or not raw:
        return None
    if raw.get("date_json"):
        return DateValue.from_dict(dict(raw["date_json"]))
    if any(key in raw for key in ("calendar", "type", "qualifier", "range", "from", "to", "phrase")):
        return DateValue.from_dict(raw)
    date = raw.get("date")
    if not date:
        return None
    precision = raw.get("precision") or raw.get("date_precision") or "exact"
    return DateValue.from_legacy(str(date), str(precision), raw.get("date2"))


# lucidlint: ignore record-shape the wire record is the JSON mapping the projection writes
def attach_date_fields(
    record: dict[str, Any],
    field: str,
    *,
    json_key: str | None = None,
    text_key: str | None = None,
) -> None:
    """Add `*_json` and `*_text` derived fields beside a dated wire field."""
    value = date_value_for(record.get(field))
    if value is None:
        return
    record[json_key or f"{field}_json"] = value.to_dict()
    record[text_key or f"{field}_text"] = date_text(value)
