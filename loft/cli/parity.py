"""B7's read-parity gate — the database projection against the file archive."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from loft.archive.archive import Archive
from loft.archive.export.archive_view import ArchiveView
from loft.archive.projection import (
    asset_contents,
    asset_differences,
    projection_differences,
    projection_json,
    resolved_items,
)
from loft.document.stages import PageStatus
from loft.live.registry import list_batches
from loft.live.review_readiness import is_ready, page_status
from loft.live.store import LiveStore
from loft.pipeline.artefacts import BatchArtefacts
from loft.pipeline.sync import BatchReadings, Readiness, document_readiness, pages_pending
from loft.records.batch_record import BatchRecord
from loft.records.boundary import Boundary
from loft.records.loft_paths import LoftPaths


@dataclass(frozen=True)
class ReviewWorkspace:
    """The file registry and work tree the review state is derived from."""

    registry_dir: Path
    work_dir: Path


def check_parity(
    archive: Archive,
    store: LiveStore,
    *,
    registry_dir: Path | None = None,
    work_dir: Path | None = None,
) -> int:
    """Print the differing published files, assets and review state; 0 when equal."""
    view = ArchiveView(store, archive)
    files_from_file = projection_json(archive)
    files_from_db = projection_json(view)
    assets_from_file = asset_contents(archive, resolved_items(archive))
    assets_from_db = asset_contents(view, resolved_items(view))
    differing = projection_differences(files_from_file, files_from_db)
    for name in differing:
        print(f"parity: {name} differs")
    asset_diffs = asset_differences(assets_from_file, assets_from_db)
    for name in asset_diffs:
        print(f"parity: {name} differs")
    workspace = _review_workspace(archive, registry_dir, work_dir)
    review_diffs = ReviewParity(store, workspace).differences()
    for finding in review_diffs:
        print(f"parity: {finding}")
    if differing or asset_diffs or review_diffs:
        print(
            f"parity: {len(differing)} file(s), {len(asset_diffs)} asset(s) and "
            f"{len(review_diffs)} review difference(s) — the flip is not ready"
        )
        return 1
    count = sum(len(assets.files) for assets in assets_from_file)
    print(f"parity: {len(files_from_file)} file(s) and {count} asset(s) equal — the database is ready to read")
    return 0


def _review_workspace(archive: Archive, registry_dir: Path | None, work_dir: Path | None) -> ReviewWorkspace:
    """Locate the file workspace whose registry/work tree defines the review state.

    Production keeps `registry/` and `work/` beside `archive/` under the
    workspace; a scratch fixture keeps them under a sibling `workspace/`.
    Explicit roots win; otherwise the archive's own root locates its workspace,
    and only a missing archive root falls back to the install's paths."""
    if registry_dir is not None and work_dir is not None:
        return ReviewWorkspace(registry_dir, work_dir)
    archive_root = getattr(getattr(archive, "store", None), "root", None)
    if isinstance(archive_root, Path):
        for candidate in (archive_root.parent, archive_root.parent / "workspace"):
            if (candidate / "registry").is_dir() or (candidate / "work").is_dir():
                return ReviewWorkspace(
                    registry_dir or candidate / "registry",
                    work_dir or candidate / "work",
                )
    return ReviewWorkspace(
        registry_dir or LoftPaths.REGISTRY_DIR,
        work_dir or LoftPaths.WORK_DIR,
    )


class ReviewParity:
    """The review state the database derives from the file workspace.

    The projection parity only covers the browse JSON; the review hub and the
    remote queue come from page statuses, document readiness and the open
    document claims. Compare those to the same facts read from the registry
    and the work tree: every page's stage status, the direct-read text the
    page carries, each document's readiness and identity, and which documents
    have an open claim (only the ones past the row check)."""

    def __init__(self, store: LiveStore, workspace: ReviewWorkspace) -> None:
        self.store: LiveStore = store
        self.workspace: ReviewWorkspace = workspace
        self.findings: list[str] = []
        self.expected_claims: set[str] = set()

    def add(self, finding: str) -> None:
        self.findings.append(finding)

    def differences(self) -> list[str]:
        if not self.workspace.registry_dir.is_dir():
            return [f"review workspace registry missing: {self.workspace.registry_dir}"]
        records = list_batches(self.workspace.registry_dir)
        stored_ids = {str(batch.batch_id) for batch in self.store.batches.all()}
        registered = {record.batch_id for record in records}
        for extra in sorted(stored_ids - registered):
            self.add(f"review batch {extra} exists only in the database")
        for record in records:
            if record.batch_id not in stored_ids:
                self.add(f"review batch {record.batch_id} is missing from the database")
                continue
            _BatchParity(self, record).run()
        self._claim_differences()
        return self.findings

    def _claim_differences(self) -> None:
        actual = {claim.origin_id for claim in self.store.claims.open_claims() if claim.origin_kind == "document"}
        for missing in sorted(self.expected_claims - actual):
            self.add(f"review claim for {missing} is missing")
        for unexpected in sorted(actual - self.expected_claims):
            self.add(f"review claim for {unexpected} is not past the row check")


class _BatchParity:
    """One registry record's review state checked against the live rows."""

    def __init__(self, review: ReviewParity, record: BatchRecord) -> None:
        self.review: ReviewParity = review
        self.record: BatchRecord = record
        self.readings: BatchReadings = BatchReadings(review.workspace.work_dir, record.batch_id)

    @property
    def store(self) -> LiveStore:
        return self.review.store

    @property
    def batch_id(self) -> str:
        return self.record.batch_id

    def run(self) -> None:
        db_pages = self._db_pages()
        if sorted(self.record.pages) != db_pages:
            self.review.add(f"review batch {self.batch_id} pages differ: {db_pages} != {sorted(self.record.pages)}")
            return
        for page in sorted(self.record.pages):
            self._page(page)
        self._readiness()
        self._documents()

    def _db_pages(self) -> list[str]:
        return sorted(
            scan.page_id.split("/", 1)[1] if scan.page_id.startswith(f"{self.batch_id}/") else scan.page_id
            for scan in self.store.batches.scans(self.batch_id)
        )

    def _page(self, page: str) -> None:
        page_id = f"{self.batch_id}/{page}"
        expected = self.readings.page_status(page)
        actual = page_status(self.store, page_id)
        if actual != expected:
            self.review.add(f"review page {page_id} status {actual.value} != {expected.value}")
        self.review.findings.extend(self._reading_differences(page))

    def _readiness(self) -> None:
        pages = sorted(self.record.pages)
        db_pending = [
            page for page in pages if page_status(self.store, f"{self.batch_id}/{page}") is PageStatus.ROWS_PENDING
        ]
        expected_pending = pages_pending(self.readings, pages)
        if db_pending != expected_pending:
            self.review.add(f"review batch {self.batch_id} pages_pending {db_pending} != {expected_pending}")
        boundaries = self.record.boundaries or []
        expected = document_readiness([list(boundary.pages) for boundary in boundaries], self.readings)
        actual = self._db_readiness()
        if actual.fully != expected.fully:
            self.review.add(f"review batch {self.batch_id} documents_ready {actual.fully} != {expected.fully}")
        if actual.partly != expected.partly:
            self.review.add(f"review batch {self.batch_id} documents_partial {actual.partly} != {expected.partly}")

    def _db_readiness(self) -> Readiness:
        ready: list[int] = []
        partial: list[int] = []
        documents = sorted(
            self.store.documents.for_batch(self.batch_id), key=lambda item: (int(item.doc_index), item.document_id)
        )
        for index, document in enumerate(documents):
            pages = [link.page_id for link in self.store.documents.pages(document.document_id)]
            if not pages:
                continue
            passed = sum(is_ready(page_status(self.store, page_id)) for page_id in pages)
            if passed == len(pages):
                ready.append(index)
            elif passed:
                partial.append(index)
        return Readiness(ready, partial)

    def _documents(self) -> None:
        boundaries = self.record.boundaries or []
        expected_ids = {f"{self.batch_id}/doc-{index + 1}" for index in range(len(boundaries))}
        for document in self.store.documents.for_batch(self.batch_id):
            if document.document_id not in expected_ids:
                self.review.add(f"review document {document.document_id} exists only in the database")
        for index, boundary in enumerate(boundaries):
            self._boundary(index, boundary)

    def _boundary(self, index: int, boundary: Boundary) -> None:
        document_id = f"{self.batch_id}/doc-{index + 1}"
        document = self.store.documents.get(document_id)
        if document is None:
            self.review.add(f"review document {document_id} is missing from the database")
            return
        pages = list(boundary.pages)
        expected_pages = [f"{self.batch_id}/{page}" for page in pages]
        actual_pages = [link.page_id for link in self.store.documents.pages(document_id)]
        if actual_pages != expected_pages:
            self.review.add(f"review document {document_id} pages {actual_pages} != {expected_pages}")
        expected_status = boundary.status or "review"
        if document.status != expected_status:
            self.review.add(f"review document {document_id} status {document.status} != {expected_status}")
        ready_page = any(is_ready(self.readings.page_status(page)) for page in pages)
        if expected_status == "review" and ready_page:
            self.review.expected_claims.add(document_id)

    def _reading_differences(self, page: str) -> list[str]:
        findings = self._direct_reading_differences(page)
        findings.extend(self._rows_reading_differences(page))
        return findings

    def _direct_reading_differences(self, page: str) -> list[str]:
        if not self.readings.printed_path(page).is_file():
            return []
        page_id = f"{self.batch_id}/{page}"
        reading = self.store.pages.reading_blob(page_id)
        if reading is None:
            return [f"review page {page_id} direct text is missing from the database"]
        findings: list[str] = []
        text_path = BatchArtefacts(self.review.workspace.work_dir, self.batch_id).text(page)
        if text_path.is_file():
            expected = text_path.read_text(encoding="utf-8")
            if expected.endswith("\n"):
                expected = expected[:-1]
            actual = "\n".join(str(line.get("text", "")) for line in reading.lines)
            if actual != expected:
                findings.append(f"review page {page_id} direct text differs")
        if not reading.is_direct():
            findings.append(f"review page {page_id} direct reading has no direct provenance")
        return findings

    def _rows_reading_differences(self, page: str) -> list[str]:
        if not self.readings.rows_path(page).is_file():
            return []
        page_id = f"{self.batch_id}/{page}"
        reading = self.store.pages.reading_blob(page_id)
        if reading is None:
            return [f"review page {page_id} reading is missing from the database"]
        raw = json.loads(self.readings.rows_path(page).read_text(encoding="utf-8"))
        expected_lines = raw.get("lines") or []
        if len(reading.lines) != len(expected_lines):
            return [f"review page {page_id} reading lines {len(reading.lines)} != {len(expected_lines)}"]
        if [line.get("text", "") for line in reading.lines] != [line.get("text", "") for line in expected_lines]:
            return [f"review page {page_id} reading text differs"]
        return []


def review_differences(store: LiveStore, registry_dir: Path, work_dir: Path) -> list[str]:
    """The review-state findings for one workspace."""
    return ReviewParity(store, ReviewWorkspace(registry_dir, work_dir)).differences()
