"""A6 — import the pipeline state from the registry and the work tree.

The registry's base records become `batches`/`scans`/`pages`; the work tree's
latest reading (rows or the strip-era layout) becomes `readings` and
`page_rows`, the drawn lines `row_adjustments`, and the registry's boundaries
`documents`/`document_pages`. The work files are read once and are not carried;
the reading blob is content-addressed, so a rebuild replays the event, not the
tree. A re-run skips a batch the store holds; a dry run writes nothing.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image

from loft.document.reading_line import ReadingLine
from loft.document.word import Word
from loft.document.words import Words
from loft.live.backup import check_marker
from loft.live.batch_row import BatchState, ScanState, page_id_of
from loft.live.document_row import DocumentPage, DocumentState, evidence_of
from loft.live.errors import LiveError
from loft.live.page_row import PageRow, PageState, reading_rows
from loft.live.pipeline_store import PipelineStore
from loft.live.registry import list_batches
from loft.live.store import LiveStore
from loft.pipeline.artefacts import BatchArtefacts
from loft.pipeline.sync import BatchReadings
from loft.records.batch_record import BatchRecord
from loft.records.loft_paths import LoftPaths
from loft.records.rows_reading import RowsReading


class PipelineImportError(LiveError):
    """A batch's work files could not be read."""


@dataclass(frozen=True)
class AdjustmentPayload:
    """A page's drawn row-correction blob and when it was written."""

    blob: bytes | None
    updated_at: str


@dataclass(frozen=True)
class PipelinePlan:
    """The batches to import and the per-kind skips."""

    plans: list[BatchPlan]
    skipped: dict[str, int]


@dataclass(frozen=True)
class PipelineCounts:
    """The import's totals and its per-batch counts."""

    counts: dict[str, int]
    per_batch: dict[str, dict[str, int]]


@dataclass(frozen=True)
class PagePlan:
    """One page's registry image, reading and correction, ready to import."""

    page: PageState
    scan: ScanState
    reading: RowsReading | None
    adjustment: bytes | None
    adjustment_at: str


@dataclass(frozen=True)
class DocumentPlan:
    """One registry boundary, ready to import."""

    document: DocumentState
    pages: tuple[str, ...]
    text: str | None


@dataclass(frozen=True)
class BatchPlan:
    """One batch's whole pipeline state."""

    batch: BatchState
    scans: tuple[ScanState, ...]
    pages: tuple[PagePlan, ...]
    documents: tuple[DocumentPlan, ...]

    @property
    def counts(self) -> dict[str, int]:
        # lucidlint: ignore record-shape the plan's counts report; the run summary's keys
        return {
            "scans": len(self.scans),
            "pages": len(self.pages),
            "readings": sum(1 for page in self.pages if page.reading is not None),
            "rows": sum(len(page.reading.lines) if page.reading is not None else 0 for page in self.pages),
            "adjustments": sum(1 for page in self.pages if page.adjustment is not None),
            "documents": len(self.documents),
            "document_pages": sum(len(document.pages) for document in self.documents),
        }


@dataclass(frozen=True)
class PipelineReport:
    """What the import did (or would do) — counts, skips, operations, result."""

    counts: dict[str, int] = field(default_factory=dict)
    per_batch: dict[str, dict[str, int]] = field(default_factory=dict)
    skipped: dict[str, int] = field(default_factory=dict)
    operations: tuple[str, ...] = ()
    dry_run: bool = False
    mismatches: tuple[str, ...] = ()


class PipelineImport:
    """The pipeline import's vocabulary."""

    COUNT_KEYS: tuple[str, ...] = (
        "batches",
        "scans",
        "pages",
        "readings",
        "rows",
        "adjustments",
        "documents",
        "document_pages",
    )
    ROW_READING = "rows"
    LAYOUT_READING = "layout"


def _batch_state(record: BatchRecord) -> BatchState:
    return BatchState(
        batch_id=record.batch_id,
        label=record.label,
        source=record.source,
        path=str(record.path),
        status=record.status,
        arrived_at=record.arrived_at,
        started_at=record.started_at,
        started_pid=record.started_pid,
        started_host=record.started_host,
        fingerprint=list(record.fingerprint),
        content_changed=record.content_changed,
    )


def _latest_json(store: PipelineStore, relative: str) -> Any | None:
    if not store.exists(relative):
        return None
    try:
        return json.loads(store.read_available(relative))
    except (ValueError, OSError) as error:
        raise PipelineImportError(f"{relative} is unreadable: {error}") from error


def _revision(reading: RowsReading | None) -> int:
    return reading.revision if reading is not None else 1


class WorkPage:
    """One page's work-tree files: its reading, words, orientation, correction."""

    def __init__(self, work_dir: Path, batch_id: str, page: str, *, folder: Path | None = None) -> None:
        self.work_dir: Path = work_dir
        self.batch_id: str = batch_id
        self.page: str = page
        self.folder: Path | None = folder
        self.store: PipelineStore = PipelineStore(work_dir)

    def direct_marker(self) -> Path | None:
        """The page's direct-read marker (printed or structured), when it was
        read in one call — the old tree's receipt for a page with no rows."""
        artefacts = BatchArtefacts(self.work_dir, self.batch_id)
        for kind in ("printed", "structured"):
            path = artefacts.marker(self.page, kind)
            if path.is_file():
                return path
        return None

    def direct_reading(self, rotation: int) -> RowsReading:
        """A direct read's text as the reading the live store keeps.

        The old printed/structured writer left the text in `<stem>.txt` beside
        its marker; the live reading has one line per line of that text with
        `box_source="direct"`, and the page's image dimensions when the scan is
        reachable. This is the same shape `BatchRun._direct_read` writes, so
        the review shows the text instead of an empty document."""
        marker = self.direct_marker()
        assert marker is not None
        text_path = BatchArtefacts(self.work_dir, self.batch_id).text(self.page)
        if text_path.is_file():
            text = text_path.read_text(encoding="utf-8")
        else:
            try:
                raw = json.loads(marker.read_text(encoding="utf-8"))
            except (ValueError, OSError) as error:
                raise PipelineImportError(f"{marker} is unreadable: {error}") from error
            text = str(raw.get("answer") or "")
        if text.endswith("\n"):
            text = text[:-1]
        width, height = 0, 0
        if self.folder is not None:
            image_path = self.folder / self.page
            if image_path.is_file():
                with Image.open(image_path) as image:
                    width, height = image.size
        lines = [
            ReadingLine(
                index=index,
                text=line,
                box=[],
                orientation=0,
                box_source=RowsReading.DIRECT_BOX_SOURCE,
                words=[],
            ).to_dict()
            for index, line in enumerate(text.splitlines())
        ]
        return RowsReading(
            page=self.page,
            width=width,
            height=height,
            rotation=rotation,
            lines=lines,
        )

    def reading(self) -> RowsReading | None:
        marker = self.direct_marker()
        if marker is not None:
            return self.direct_reading(self._file_rotation())
        stem = Path(self.page).stem
        for kind in (PipelineImport.ROW_READING, PipelineImport.LAYOUT_READING):
            raw = _latest_json(self.store, f"{self.batch_id}/ocr-guess/{stem}.{kind}.json")
            if raw is not None:
                return RowsReading.from_dict(raw)
        return None

    def _file_rotation(self) -> int:
        path = self.work_dir / self.batch_id / "oriented" / "rotations.json"
        if not path.is_file():
            return 0
        try:
            entry = json.loads(path.read_text(encoding="utf-8")).get(self.page) or {}
        except (ValueError, OSError) as error:
            raise PipelineImportError(f"{path} is unreadable: {error}") from error
        return int(entry.get("degrees") or 0)

    def words(self) -> tuple[Word, ...]:
        raw = _latest_json(self.store, f"{self.batch_id}/ocr-guess/{Path(self.page).stem}.{Words.FILE}")
        return tuple(Words.from_dict(raw)) if raw else ()

    def rotation(self, reading: RowsReading | None) -> int:
        path = self.work_dir / self.batch_id / "oriented" / "rotations.json"
        if not path.is_file():
            return reading.rotation if reading is not None else 0
        try:
            entry = json.loads(path.read_text(encoding="utf-8")).get(self.page) or {}
        except (ValueError, OSError) as error:
            raise PipelineImportError(f"{path} is unreadable: {error}") from error
        return int(entry.get("degrees") or (reading.rotation if reading is not None else 0))

    def adjustment(self) -> AdjustmentPayload:
        path = self.work_dir / self.batch_id / "ocr-guess" / f"{Path(self.page).stem}.row-adjustments.json"
        if not path.is_file():
            return AdjustmentPayload(None, "")
        return AdjustmentPayload(path.read_bytes(), datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat())

    def plan(
        self,
        batch: BatchState,
        sha: str,
        ordinal: int,
        # lucidlint: ignore record-shape classify.json's wire; test_pipeline_import.py:64 has no confidences
        classify: dict[str, Any],
        readings: BatchReadings,
    ) -> PagePlan:
        raw = self.reading()
        words = self.words()
        rotation = self.rotation(raw)
        revision = _revision(raw)
        page_id = page_id_of(self.batch_id, self.page)
        blob = (
            replace(raw, words=words).for_page(page_id, rotation=rotation, revision=revision)
            if raw is not None
            else None
        )
        adjustment_payload = self.adjustment()
        return PagePlan(
            page=PageState(
                page_id=page_id,
                image_asset_id=page_id,
                sha256=sha,
                revision=revision,
                rotation=rotation,
                category=str((classify.get(self.page) or {}).get("kind", "")),
                status=readings.page_status(self.page).value,
            ),
            scan=ScanState.of(batch, self.page, sha, ordinal),
            reading=blob,
            adjustment=adjustment_payload.blob,
            adjustment_at=adjustment_payload.updated_at,
        )


def _document_state(store: LiveStore, batch_id: str, index: int, boundary: Any) -> DocumentPlan:
    item = store.items.get(boundary.item_id) if boundary.item_id else None
    evidence = evidence_of(item)
    text = boundary.confirmation.text if boundary.confirmation else None
    document = DocumentState(
        document_id=f"{batch_id}/doc-{index + 1}",
        item_id=boundary.item_id or None,
        batch_id=batch_id,
        doc_index=index + 1,
        title=evidence.title,
        date_json=evidence.date_json,
        date=evidence.date,
        date2=evidence.date2,
        date_precision=evidence.date_precision,
        status=str(boundary.status or "review"),
        greeting=boundary.greeting,
        signoff=boundary.signoff,
        text_sha=hashlib.sha256(text.encode("utf-8")).hexdigest() if text is not None else None,
        confirmed_at=boundary.confirmation.confirmed_at if boundary.confirmation else None,
    )
    pages = tuple(page_id_of(batch_id, page) for page in boundary.pages)
    return DocumentPlan(document=document, pages=pages, text=text)


def _plan_documents(store: LiveStore, record: BatchRecord) -> tuple[DocumentPlan, ...]:
    documents: list[DocumentPlan] = []
    for index, boundary in enumerate(record.boundaries or []):
        documents.append(_document_state(store, record.batch_id, index, boundary))
    return tuple(documents)


def _plan_batch(record: BatchRecord, store: LiveStore, work_dir: Path) -> BatchPlan:
    batch = _batch_state(record)
    work = PipelineStore(work_dir)
    classify = _latest_json(work, f"{record.batch_id}/classify.json") or {}
    readings = BatchReadings(work_dir, record.batch_id)
    pages = tuple(
        WorkPage(work_dir, record.batch_id, page, folder=record.path).plan(
            batch, record.pages[page], ordinal, classify, readings
        )
        for ordinal, page in enumerate(sorted(record.pages))
    )
    return BatchPlan(
        batch=batch,
        scans=tuple(page.scan for page in pages),
        pages=pages,
        documents=_plan_documents(store, record),
    )


def _plan(store: LiveStore, registry_dir: Path, work_dir: Path) -> PipelinePlan:
    plans: list[BatchPlan] = []
    skipped = {"batches": 0}
    for record in sorted(list_batches(registry_dir), key=lambda entry: entry.batch_id):
        if store.batches.get(record.batch_id) is not None:
            skipped["batches"] += 1
            continue
        plans.append(_plan_batch(record, store, work_dir))
    return PipelinePlan(plans, skipped)


def _counts(plans: list[BatchPlan]) -> PipelineCounts:
    counts = {key: 0 for key in PipelineImport.COUNT_KEYS}
    per_batch: dict[str, dict[str, int]] = {}
    for plan in plans:
        batch_counts = plan.counts
        per_batch[plan.batch.batch_id] = batch_counts
        counts["batches"] += 1
        for key, value in batch_counts.items():
            counts[key] += value
    return PipelineCounts(counts, per_batch)


def _expected_rows(plan: PagePlan) -> tuple[PageRow, ...]:
    if plan.reading is None:
        return ()
    return reading_rows(
        plan.page.page_id,
        plan.reading,
        revision=plan.page.revision,
        corrected=bool(plan.reading.corrected),
    )


def _compare_batch(store: LiveStore, plan: BatchPlan) -> list[str]:
    stored = store.batches.get(plan.batch.batch_id)
    if stored is None:
        return [f"batch {plan.batch.batch_id} is missing after import"]
    findings: list[str] = []
    if replace(stored, version=0) != plan.batch:
        findings.append(f"batch {plan.batch.batch_id} differs from the registry record")
    if store.batches.scans(plan.batch.batch_id) != plan.scans:
        findings.append(f"batch {plan.batch.batch_id} scans differ")
    return findings


def _reading_differs(store: LiveStore, plan: PagePlan) -> bool:
    """Whether the stored reading blob equals the plan's reading wire."""
    if plan.reading is None:
        return False
    stored_blob = store.pages.reading_blob(plan.page.page_id)
    return stored_blob is None or stored_blob.to_dict() != plan.reading.to_dict()


def _compare_page(store: LiveStore, plan: PagePlan) -> list[str]:
    stored = store.pages.get(plan.page.page_id)
    if stored is None or replace(stored, event_seq=0) != plan.page:
        return [f"page {plan.page.page_id} differs from the registry record"]
    findings: list[str] = []
    stored_reading = store.pages.reading(plan.page.page_id)
    if plan.reading is None:
        if stored_reading is not None:
            findings.append(f"page {plan.page.page_id} has an unexpected reading")
    elif stored_reading is None:
        findings.append(f"page {plan.page.page_id} reading is missing")
    else:
        if _reading_differs(store, plan):
            findings.append(f"page {plan.page.page_id} reading differs")
        if stored_reading.corrected_sha != plan.reading.corrected:
            findings.append(f"page {plan.page.page_id} corrected sha differs")
    if tuple(replace(row, event_seq=0) for row in store.pages.rows(plan.page.page_id)) != _expected_rows(plan):
        findings.append(f"page {plan.page.page_id} rows differ")
    stored_adjustment = store.pages.adjustment(plan.page.page_id)
    if plan.adjustment is None:
        if stored_adjustment is not None:
            findings.append(f"page {plan.page.page_id} has an unexpected adjustment")
    elif stored_adjustment is None:
        findings.append(f"page {plan.page.page_id} adjustment is missing")
    elif stored_adjustment.sha256 != hashlib.sha256(plan.adjustment).hexdigest():
        findings.append(f"page {plan.page.page_id} adjustment sha differs")
    return findings


def _compare_document(store: LiveStore, plan: DocumentPlan) -> list[str]:
    stored = store.documents.get(plan.document.document_id)
    if stored is None or replace(stored, version=0) != plan.document:
        return [f"document {plan.document.document_id} differs from the boundary"]
    expected_pages = tuple(
        DocumentPage(document_id=plan.document.document_id, page_id=page_id, ordinal=index)
        for index, page_id in enumerate(plan.pages)
    )
    if store.documents.pages(plan.document.document_id) != expected_pages:
        return [f"document {plan.document.document_id} pages differ"]
    return []


def _compare(store: LiveStore, plans: list[BatchPlan]) -> tuple[str, ...]:
    findings: list[str] = []
    # lucidlint: ignore loop-pipeline three checks' findings are gathered per plan; no single collection is built
    for plan in plans:
        findings.extend(_compare_batch(store, plan))
        # lucidlint: ignore loop-pipeline each page's findings are gathered from its own check; no collection is built
        for page in plan.pages:
            findings.extend(_compare_page(store, page))
        # lucidlint: ignore loop-pipeline each document's findings are gathered from its own check
        for document in plan.documents:
            findings.extend(_compare_document(store, document))
    return tuple(findings)


def import_pipeline(
    store: LiveStore,
    workspace: Path,
    *,
    backup_marker: Path,
    dry_run: bool = False,
) -> PipelineReport:
    """Import every registry batch, its pages/readings and its boundaries."""
    check_marker(backup_marker)
    registry_dir = workspace / LoftPaths.REGISTRY
    work_dir = workspace / LoftPaths.WORK
    pipeline_plan = _plan(store, registry_dir, work_dir)
    plans, skipped = pipeline_plan.plans, pipeline_plan.skipped
    pipeline_counts = _counts(plans)
    counts, per_batch = pipeline_counts.counts, pipeline_counts.per_batch
    operations_list: list[str] = []
    for plan in plans:
        operations_list.append(f"batch {plan.batch.batch_id}")
        operations_list.extend(f"page {page.page.page_id}" for page in plan.pages)
        operations_list.extend(f"document {document.document.document_id}" for document in plan.documents)
    operations = tuple(operations_list)
    if dry_run:
        return PipelineReport(
            counts=counts,
            per_batch=per_batch,
            skipped=skipped,
            operations=operations,
            dry_run=True,
        )
    if plans:
        with store.change(actor="import", note="pipeline state") as change:
            for plan in plans:
                change.batches.save(plan.batch, plan.scans)
                for page in plan.pages:
                    change.pages.save(
                        page.page,
                        reading=page.reading,
                        adjustment=page.adjustment,
                        adjustment_at=page.adjustment_at,
                    )
                for document in plan.documents:
                    change.documents.save(document.document, document.pages, text=document.text)
    return PipelineReport(
        counts=counts,
        per_batch=per_batch,
        skipped=skipped,
        operations=operations,
        dry_run=False,
        mismatches=_compare(store, plans),
    )
