"""The grouping compatibility exporter — the old boundaries the hub reads.

TECHSPEC/08 §19.4 and REWRITE-PLAN B6d: from the flip the documents are rows,
but the grouping scorer's file (`boundaries.json`) and the batch record's
`boundaries` list are what the review hub and the confirmation path parse. This
exporter writes both from the live documents, in document order and the old
wire shape, after a grouping change.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

from loft.document.document import DocumentStatus
from loft.live.document_row import DocumentState
from loft.live.pipeline_store import PipelineStore
from loft.live.protocols import BatchStore
from loft.live.registry import load_batch, record_path
from loft.pipeline.artefacts import BatchArtefacts
from loft.records.batch_record import BatchRecord
from loft.records.boundary import Boundary
from loft.records.confirmation import Confirmation


class BoundariesCompatibility:
    """Write one batch's boundaries from its live documents."""

    def __init__(self, store: BatchStore, work_dir: Path, registry_dir: Path) -> None:
        self.store: BatchStore = store
        self.work_dir: Path = work_dir
        self.registry_dir: Path = registry_dir

    def write(self, batch_id: str) -> tuple[str, ...]:
        """Rewrite `boundaries.json` and the record's boundaries; their paths."""
        boundaries = self._boundaries(batch_id)
        path = BatchArtefacts(self.work_dir, batch_id).boundaries
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps([boundary.to_dict() for boundary in boundaries], indent=1, ensure_ascii=False) + "\n"
        _ = PipelineStore(self.work_dir).write(str(path.relative_to(self.work_dir)), text)
        self._write_record(batch_id, boundaries)
        return (str(path),)

    def write_record(self, batch_id: str) -> None:
        """Rewrite the registry record only — the confirmation path's export.

        The old confirmation never touched `boundaries.json`; the hub merges the
        record's status, so the file keeps the grouping's draft and the record
        carries the review."""
        self._write_record(batch_id, self._boundaries(batch_id))

    def write_status(self, batch_id: str, status: str) -> None:
        """Requeue the record from the live rows — the correction's export,
        never reading the old registry record when the batch row exists."""
        record = self._record(batch_id, self._boundaries(batch_id))
        if record.status == status and not record.started_at:
            return
        record.status = status
        record.started_at = ""
        record.started_pid = 0
        record.started_host = ""
        self._write(record)

    def _boundaries(self, batch_id: str) -> list[Boundary]:
        return [self._boundary(document) for document in self.store.documents.for_batch(batch_id)]

    def _write_record(self, batch_id: str, boundaries: list[Boundary]) -> None:
        self._write(self._record(batch_id, boundaries))

    def _record(self, batch_id: str, boundaries: list[Boundary]) -> BatchRecord:
        batch = self.store.batches.get(batch_id)
        if batch is None:
            record = load_batch(batch_id, self.registry_dir)
            record.boundaries = boundaries
            return record
        pages = {str(scan.page_id).split("/", 1)[1]: str(scan.sha256) for scan in self.store.batches.scans(batch_id)}
        return BatchRecord(
            batch_id=str(batch.batch_id),
            path=Path(str(batch.path)),
            label=str(batch.label),
            source=str(batch.source),
            status=str(batch.status),
            arrived_at=str(batch.arrived_at),
            started_at=str(batch.started_at),
            started_pid=int(batch.started_pid),
            started_host=str(batch.started_host),
            pages=pages,
            fingerprint=[str(sha) for sha in batch.fingerprint],
            boundaries=boundaries,
            content_changed=bool(batch.content_changed),
        )

    def _write(self, record: BatchRecord) -> None:
        _ = PipelineStore(self.registry_dir).write(
            record_path(record.batch_id, self.registry_dir).name,
            json.dumps(record.to_dict(), indent=1, ensure_ascii=False) + "\n",
        )

    def _boundary(self, document: DocumentState) -> Boundary:
        """One document as the boundary the review flow parses."""
        pages = [page.page_id.split("/", 1)[1] for page in self.store.documents.pages(document.document_id)]
        confirmation = None
        if document.confirmed_at:
            text = None
            if document.text_sha:
                text = self.store.content.get(document.text_sha).decode("utf-8")
            confirmation = Confirmation(
                batch_id=document.batch_id,
                doc_index=document.doc_index,
                text=text,
                confirmed_at=document.confirmed_at,
                # the document row's facts travel with the decision: the
                # review surface shows them when the document is reopened
                title=document.title or "",
                date=document.date or "",
                date_precision=document.date_precision or "",
            )
        status: DocumentStatus | None = None if document.status == "review" else cast(DocumentStatus, document.status)
        return Boundary(
            pages=pages,
            greeting=document.greeting,
            signoff=document.signoff,
            status=status,
            confirmation=confirmation,
            item_id=document.item_id or "",
        )
