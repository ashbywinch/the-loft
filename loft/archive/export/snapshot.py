"""The snapshot of the database that a read-model release is published from.

The snapshot captures one consistent set of browse and review files while the
store's lock is held; the network upload happens after the snapshot returns,
so no database lock is held across an object-store write.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar

from loft.archive.archive import Archive
from loft.archive.export.archive_view import ArchiveView
from loft.archive.export.media_source import MediaSource
from loft.archive.export.read_model_file import ReadModelFile
from loft.archive.operational.last_verified import Continuity
from loft.archive.projection import projection_json
from loft.document.document import Document
from loft.live.claim_row import ClaimState
from loft.live.file_store import MemoryStore
from loft.live.review_batches import batch_reviews
from loft.live.review_readiness import is_ready, page_status
from loft.live.store import LiveStore
from loft.live.tables import EventsTable


def _json_bytes(payload: Any) -> bytes:
    return json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=False).encode("utf-8")


def _parsed_box(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


@dataclass(frozen=True)
class Snapshot:
    """One consistent read-model snapshot of the live database."""

    BROWSE_FILES: ClassVar[tuple[str, ...]] = (
        "index.json",
        "people.json",
        "places.json",
        "orgs.json",
        "themes.json",
        "imports.json",
        "transcripts.json",
        "search.json",
    )

    seq: int
    published_at: str
    files: tuple[ReadModelFile, ...]
    content: tuple[str, ...]
    media: tuple[MediaSource, ...] = ()

    @classmethod
    def capture(cls, store: LiveStore, *, now: datetime) -> Snapshot:
        """Capture the snapshot under the store's lock; return with it free."""
        if now.tzinfo is None:
            raise ValueError("snapshot time must be timezone-aware")
        moment = now.astimezone(UTC)
        with store.lock:
            return cls._capture(store, moment)

    @classmethod
    def _capture(cls, store: LiveStore, now: datetime) -> Snapshot:
        files: dict[str, bytes] = {}
        view = ArchiveView(store, Archive(MemoryStore()))
        derived = projection_json(view, today=now.date())
        for name in cls.BROWSE_FILES:
            files[name] = derived[name].encode("utf-8")
        continuity = Continuity.read(store.connection).wire(now)
        files["continuity.json"] = (
            json.dumps(asdict(continuity), indent=1, sort_keys=True, ensure_ascii=False) + "\n"
        ).encode("utf-8")
        files["batches.json"] = _json_bytes(cls._batches(store))
        files.update(cls._review(store))
        content = sorted({sha for sha in cls._content_shas(store) if sha})
        model_files = tuple(ReadModelFile(path=path, body=files[path]) for path in sorted(files))
        return cls(
            seq=EventsTable(store.connection).max_seq(),
            published_at=now.isoformat(),
            files=model_files,
            content=tuple(content),
            media=cls._media(store),
        )

    @classmethod
    def _media(cls, store: LiveStore) -> tuple[MediaSource, ...]:
        sources: list[MediaSource] = []
        seen_pages: set[str] = set()
        for batch in store.batches.all():
            for scan in store.batches.scans(batch.batch_id):
                page_id = str(scan.page_id)
                if page_id in seen_pages:
                    continue
                seen_pages.add(page_id)
                sources.append(MediaSource("page", page_id, str(scan.path), "image/jpeg"))
        for item in store.items.all():
            for link in store.items.assets(item.id):
                record = store.items.asset(link.asset_id)
                if record is None or not record.mime.startswith("image/"):
                    continue
                sources.append(MediaSource("asset", f"{item.id}/{link.file}", str(record.path), record.mime))
        return tuple(sources)

    @classmethod
    # lucidlint: ignore record-shape the batches.json envelope is the release wire
    def _batches(cls, store: LiveStore) -> dict[str, Any]:
        """Every batch with its page metadata and documents (no row sets)."""
        batches: list[dict[str, Any]] = []
        ordered = sorted(store.batches.all(), key=lambda item: (str(item.arrived_at), str(item.batch_id)), reverse=True)
        for batch in ordered:
            batch_id = str(batch.batch_id)
            pages: dict[str, dict[str, Any]] = {}
            page_to_document: dict[str, str] = {}
            for document in store.documents.for_batch(batch_id):
                for link in store.documents.pages(document.document_id):
                    page_to_document[str(link.page_id)] = str(document.document_id)
            for scan in store.batches.scans(batch_id):
                page_id = str(scan.page_id)
                name = page_id.split("/", 1)[1] if page_id.startswith(f"{batch_id}/") else page_id
                page = store.pages.get(page_id)
                status = None if page is None else page_status(store, page_id)
                page_wire = (
                    None
                    if page is None or status is None
                    else {**page.to_dict(), "status": status.value, "ready": is_ready(status)}
                )
                # lucidlint: ignore record-shape one page entry in batches.json is the release wire
                entry: dict[str, Any] = {
                    "scan": scan.to_dict(),
                    "page": page_wire,
                }
                if page_id in page_to_document:
                    entry["document_id"] = page_to_document[page_id]
                pages[name] = entry
            documents: list[dict[str, Any]] = []
            for document in sorted(
                store.documents.for_batch(batch_id), key=lambda item: (int(item.doc_index), str(item.document_id))
            ):
                names: list[str] = []
                for link in store.documents.pages(document.document_id):
                    page_id = str(link.page_id)
                    names.append(page_id.split("/", 1)[1] if page_id.startswith(f"{batch_id}/") else page_id)
                documents.append({**document.to_dict(), "pages": names})
            batches.append({**batch.to_dict(), "pages": pages, "documents": documents})
        # lucidlint: ignore record-shape the batches.json envelope is the release wire
        return {"batches": batches}

    @classmethod
    def _open_document_ids(cls, claims: tuple[ClaimState, ...]) -> tuple[str, ...]:
        document_ids: list[str] = []
        for claim in claims:
            if claim.origin_kind == "document" and claim.origin_id not in document_ids:
                document_ids.append(claim.origin_id)
            elif claim.subject_kind == "document" and claim.subject_id not in document_ids:
                document_ids.append(claim.subject_id)
        return tuple(document_ids)

    @classmethod
    def _review(cls, store: LiveStore) -> dict[str, bytes]:
        claims = store.claims.open_claims()
        open_ids = cls._open_document_ids(claims)
        # Every draft-status document is readable by the review surface (a batch
        # before the row check has waiting documents, not just claim-backed
        # ones); only the open claims are the queue index.
        file_ids = list(open_ids)
        for review in batch_reviews(store):
            for document in store.documents.for_batch(review.batch_id):
                if document.status == Document.DRAFT and document.document_id not in file_ids:
                    file_ids.append(document.document_id)
        documents: list[dict[str, Any]] = []
        open_documents: dict[str, list[str]] = {}
        files: dict[str, bytes] = {}
        for document_id in file_ids:
            document = store.documents.get(document_id)
            if document is None:
                continue
            if document_id in open_ids:
                # lucidlint: ignore record-shape the review-index document summary is the release wire
                documents.append(
                    {
                        "document_id": document.document_id,
                        "batch_id": document.batch_id,
                        "doc_index": document.doc_index,
                        "title": document.title,
                        "status": document.status,
                    }
                )
                open_documents.setdefault(document.batch_id, []).append(document.document_id)
            doc_claims = [
                claim
                for claim in claims
                if (claim.origin_kind == "document" and claim.origin_id == document_id)
                or (claim.subject_kind == "document" and claim.subject_id == document_id)
            ]
            # lucidlint: ignore record-shape one open document's review payload is the release wire
            payload = {
                "document": document.to_dict(),
                "claims": [claim.to_dict() for claim in doc_claims],
                "pages": [cls._page(store, page.page_id) for page in store.documents.pages(document_id)],
            }
            files[f"review/{document_id}.json"] = _json_bytes(payload)
        batches = []
        for review in batch_reviews(store):
            # lucidlint: ignore record-shape the review-index batch summary is the release wire
            batches.append(
                {
                    "batch_id": review.batch_id,
                    "label": str(review.batch.label),
                    "status": str(review.batch.status),
                    "pages": dict(review.pages),
                    "boundaries": [boundary.to_dict() for boundary in review.boundaries],
                    "pages_pending": list(review.pages_pending),
                    "documents_ready": list(review.documents_ready),
                    "documents_partial": list(review.documents_partial),
                    "documents": open_documents.get(review.batch_id, []),
                }
            )
        # lucidlint: ignore record-shape the review/index.json envelope is the release wire
        index = {
            "claims": [claim.to_dict() for claim in claims],
            "batches": batches,
            "documents": documents,
        }
        files["review/index.json"] = _json_bytes(index)
        return files

    @classmethod
    # lucidlint: ignore record-shape one review page's payload is the release wire
    def _page(cls, store: LiveStore, page_id: str) -> dict[str, Any]:
        page = store.pages.require(page_id)
        reading_state = store.pages.reading(page_id)
        reading_blob = store.pages.reading_blob(page_id)
        adjustment_state = store.pages.adjustment(page_id)
        adjustment = None
        if adjustment_state is not None:
            adjustment = dict(adjustment_state.to_dict())
            adjustment["drawn"] = json.loads(store.content.get(adjustment_state.sha256).decode("utf-8"))
        status = page_status(store, page_id)
        page_wire = {**page.to_dict(), "status": status.value, "ready": is_ready(status)}
        # lucidlint: ignore record-shape one review page's payload is the release wire
        return {
            "page": page_wire,
            "reading_state": None if reading_state is None else reading_state.to_dict(),
            "reading": None if reading_blob is None else reading_blob.to_dict(),
            "rows": [cls._row(row) for row in store.pages.rows(page_id)],
            "adjustment": adjustment,
            "checks": [check.to_dict() for check in store.pages.checks(page_id)],
            "links": [link.to_dict() for link in store.pages.links(page_id)],
        }

    @staticmethod
    # lucidlint: ignore record-shape the page-row read-model wire; PageRow has no wire method
    def _row(row: Any) -> dict[str, Any]:
        # lucidlint: ignore record-shape the page-row read-model wire; PageRow has no wire method
        return {
            "ordinal": row.ordinal,
            "source": row.source,
            "trust": row.trust,
            "text": row.text,
            "box": _parsed_box(row.box),
            "kind": row.kind,
            "orientation": row.orientation,
            "revision": row.revision,
        }

    @classmethod
    def _content_shas(cls, store: LiveStore) -> set[str]:
        shas: set[str] = set()
        for item in store.items.all():
            shas.update(content.sha256 for content in store.items.contents(item.id))
            for link in store.items.assets(item.id):
                record = store.items.asset(link.asset_id)
                if record is not None:
                    shas.add(record.sha256)
        for claim in store.claims.open_claims():
            if claim.evidence_sha:
                shas.add(claim.evidence_sha)
        document_ids = list(cls._open_document_ids(store.claims.open_claims()))
        for batch in store.batches.all():
            for document in store.documents.for_batch(batch.batch_id):
                if document.status == Document.DRAFT and document.document_id not in document_ids:
                    document_ids.append(document.document_id)
        for document_id in document_ids:
            document = store.documents.get(document_id)
            if document is not None and document.text_sha:
                shas.add(document.text_sha)
            for page_link in store.documents.pages(document_id):
                reading = store.pages.reading(page_link.page_id)
                if reading is not None:
                    shas.update(sha for sha in (reading.reading_sha, reading.corrected_sha) if sha)
                adjustment = store.pages.adjustment(page_link.page_id)
                if adjustment is not None:
                    shas.add(adjustment.sha256)
        return shas
