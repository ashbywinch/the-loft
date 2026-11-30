"""batch_from_payload."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from loft.live.batch_row import BatchBundle, BatchState, ScanState

if TYPE_CHECKING:
    pass


# lucidlint: ignore record-shape the event payload wire batch_from_payload decodes; the class owns the shape
def batch_from_payload(payload: dict[str, Any]) -> BatchBundle:
    """The batch and scans an event carries."""
    raw = payload["batch"]
    batch = BatchState(
        batch_id=str(raw["batch_id"]),
        label=str(raw.get("label") or ""),
        source=str(raw.get("source") or ""),
        path=str(raw["path"]),
        status=str(raw["status"]),
        arrived_at=str(raw.get("arrived_at") or ""),
        started_at=str(raw.get("started_at") or ""),
        started_pid=int(raw.get("started_pid") or 0),
        started_host=str(raw.get("started_host") or ""),
        fingerprint=[str(value) for value in raw.get("fingerprint") or []],
        content_changed=bool(raw.get("content_changed")),
    )
    scans = tuple(
        ScanState(
            scan_id=str(entry["scan_id"]),
            batch_id=str(entry["batch_id"]),
            page_id=str(entry["page_id"]),
            sha256=str(entry["sha256"]),
            path=str(entry["path"]),
            ordinal=int(entry["ordinal"]),
            created_at=str(entry.get("created_at") or ""),
        )
        for entry in payload.get("scans") or []
    )
    return BatchBundle(batch=batch, scans=scans)
