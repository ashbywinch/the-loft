"""Import today's review queues as claim rows (C1).

TECHSPEC/05 §18.7: the queue is a view over `claims`, and the hub's open items
are its origins — an import session, a document awaiting review, an unfinished
memory and a failed integrity check. The import is idempotent: an origin that
already has an open claim is left alone, so a second run opens nothing.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from loft.archive.archive import Archive
from loft.live.claim_row import ClaimOpening
from loft.live.file_store import DiskStore
from loft.live.registry import list_batches
from loft.live.review_readiness import document_past_row_check, is_ready
from loft.live.store import LiveStore
from loft.pipeline.sync import BatchReadings
from loft.records.loft_paths import LoftPaths


@dataclass(frozen=True)
class ClaimImportReport:
    """What the import opened, and which origins already had an open claim."""

    opened: tuple[str, ...]
    already: tuple[str, ...]

    def to_dict(self) -> dict[str, list[str]]:
        return {"opened": list(self.opened), "already": list(self.already)}


def import_claims(
    store: LiveStore,
    *,
    integrity_findings: Iterable[str] = (),
    actor: str = "import",
) -> ClaimImportReport:
    """Open one claim per open queue item; a second run is a no-op.

    ``integrity_findings`` is the weekly check's report: a failed check is a
    claim, so the check produces work rather than a log line."""
    openings = list(openings_for(store, integrity_findings))
    if not openings:
        return ClaimImportReport((), ())
    opened: list[str] = []
    already: list[str] = []
    with store.change(actor=actor, note="import review claims") as change:
        for opening in openings:
            existing = change.claims.open_for(opening.origin_kind, opening.origin_id)
            claim = change.claims.open_claim(opening)
            (already if existing is not None else opened).append(claim.claim_id)
    return ClaimImportReport(tuple(opened), tuple(already))


def planned_openings(store: LiveStore, integrity_findings: Iterable[str] = ()) -> tuple[ClaimOpening, ...]:
    """The queue items that would open a new claim — what a dry run plans."""
    return tuple(
        opening
        for opening in openings_for(store, integrity_findings)
        if store.claims.open_for(opening.origin_kind, opening.origin_id) is None
    )


def planned_openings_from_files(
    store: LiveStore,
    *,
    archive_dir: Path,
    workspace: Path,
    integrity_findings: Iterable[str] = (),
) -> Iterator[ClaimOpening]:
    """The dry-run plan: today's open queues as the old tree holds them.

    The migration's dry run writes nothing, so it cannot read the rows it
    would import; the same queues come from the registry/work tree and the
    archive's own tables instead. The filters match `openings_for` and
    existing open claims are skipped, so the plan equals the real import."""
    yield from _file_document_openings(store, workspace)
    yield from _archive_openings(store, archive_dir)
    for finding in integrity_findings:
        digest = hashlib.sha256(finding.encode("utf-8")).hexdigest()
        opening = ClaimOpening(
            origin_kind="integrity",
            origin_id=f"integrity-{digest[:16]}",
            subject_kind="integrity",
            subject_id=digest,
            phase="disposition",
            evidence=finding,
        )
        if _is_new(store, opening):
            yield opening


def _is_new(store: LiveStore, opening: ClaimOpening) -> bool:
    return store.claims.open_for(opening.origin_kind, opening.origin_id) is None


def _file_document_openings(store: LiveStore, workspace: Path) -> Iterator[ClaimOpening]:
    for record in sorted(list_batches(workspace / LoftPaths.REGISTRY), key=lambda item: item.batch_id):
        readings = BatchReadings(workspace / LoftPaths.WORK, record.batch_id)
        for index, boundary in enumerate(record.boundaries or []):
            if (boundary.status or "review") != "review":
                continue
            if not any(is_ready(readings.page_status(page)) for page in boundary.pages):
                continue
            document_id = f"{record.batch_id}/doc-{index + 1}"
            pages = ",".join(f"{record.batch_id}/{page}" for page in boundary.pages)
            opening = ClaimOpening(
                origin_kind="document",
                origin_id=document_id,
                subject_kind="document",
                subject_id=document_id,
                phase="disposition",
                evidence=f"{document_id}: {pages}",
            )
            if _is_new(store, opening):
                yield opening


def _archive_openings(store: LiveStore, archive_dir: Path) -> Iterator[ClaimOpening]:
    archive = Archive(DiskStore(archive_dir))
    imports = archive.get_identity("imports")
    for session in getattr(imports, "imports", ()):
        if session.status != "pending":
            continue
        opening = ClaimOpening(
            origin_kind="import",
            origin_id=session.id,
            subject_kind="review_session",
            subject_id=session.id,
            phase="identity",
            evidence=session.title,
        )
        if _is_new(store, opening):
            yield opening
    for item_id in sorted(archive.item_ids()):
        item = archive.get_item(item_id)
        if item is None or item.status != "draft":
            continue
        opening = ClaimOpening(
            origin_kind="memory",
            origin_id=item.id,
            subject_kind="item",
            subject_id=item.id,
            phase="population",
            evidence=item.title,
        )
        if _is_new(store, opening):
            yield opening


def openings_for(store: LiveStore, integrity_findings: Iterable[str] = ()) -> Iterator[ClaimOpening]:
    """Every open queue item, as the claim it should become."""
    for document in store.documents.all():
        if document.status != "review":
            continue
        if not document_past_row_check(store, document.document_id):
            continue
        pages = ",".join(page.page_id for page in store.documents.pages(document.document_id))
        yield ClaimOpening(
            origin_kind="document",
            origin_id=document.document_id,
            subject_kind="document",
            subject_id=document.document_id,
            phase="disposition",
            evidence=f"{document.document_id}: {pages}",
        )
    for session_id in store.reviews.session_ids():
        session = store.reviews.session(session_id)
        if session is None or session.status != "pending":
            continue
        yield ClaimOpening(
            origin_kind="import",
            origin_id=session_id,
            subject_kind="review_session",
            subject_id=session_id,
            phase="identity",
            evidence=session.title,
        )
    for item in store.items.all():
        if item.status != "draft":
            continue
        yield ClaimOpening(
            origin_kind="memory",
            origin_id=item.id,
            subject_kind="item",
            subject_id=item.id,
            phase="population",
            evidence=item.title,
        )
    for finding in integrity_findings:
        digest = hashlib.sha256(finding.encode("utf-8")).hexdigest()
        yield ClaimOpening(
            origin_kind="integrity",
            origin_id=f"integrity-{digest[:16]}",
            subject_kind="integrity",
            subject_id=digest,
            phase="disposition",
            evidence=finding,
        )
