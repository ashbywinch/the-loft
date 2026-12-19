"""The two-app sync contract (TECHSPEC/04 §17.5, MULTI-DOC-IMPORT-PRD.md R14).

The backend owns the archive's write seam; the frontend proposes, the
backend records. This module is the shared contract:
- the confirmation payload shape (validated before anything is recorded);
- the frontend's ``Outbox`` — the catch-up backlog for real-time pushes
  that failed (the laptop was off); the backend pulls it and the website
  marks items received;

Nothing confirmed is ever lost to a failed push.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, NamedTuple

from PIL import Image, ImageOps

from loft.app.api.row_correction import RowCorrection
from loft.archive.archive import Archive, ArchiveError
from loft.archive.compat_documents import BoundariesCompatibility
from loft.archive.memory import ChatClient, Knowledge
from loft.document.document import Document
from loft.document.document_facts import DocumentFacts
from loft.document.page_size import PageSize
from loft.document.rectangle import Rectangle
from loft.document.row import Row
from loft.document.row_adjustments import RowAdjustments
from loft.document.row_tint import RowTint
from loft.document.rows.render import row_tints
from loft.document.rows.rows import Rows
from loft.document.stages import PageStatus
from loft.document.traces import Traces
from loft.document.words import Words
from loft.live.atomic import atomic_write
from loft.live.batch_row import page_id_of
from loft.live.document_writes import DocumentDecision
from loft.live.errors import NotFound
from loft.live.file_store import DiskStore  # noqa: F401 — the architecture test's store-layer marker
from loft.live.pipeline_store import PipelineStore
from loft.live.registry import RegistryError, load_batch, record_path, set_status
from loft.pipeline.artefacts import BatchArtefacts
from loft.pipeline.identification import Identification
from loft.pipeline.identify import identify
from loft.pipeline.layout import (
    Layout,
    build_layout,
    load_layout_store,
    rotate_detections,
)
from loft.pipeline.model.orientation_report import OrientationReport
from loft.pipeline.model.unsure_word import UnsureWord
from loft.pipeline.model.vlm import orientation_report, selfreport_words
from loft.pipeline.stage_table import classification_of
from loft.pipeline.transcribe.printed import printed_transcript, structured_transcript
from loft.pipeline.transcribe.row_texts import RowTexts
from loft.records.batch_record import BatchRecord
from loft.records.boundary import Boundary
from loft.records.loft_paths import LoftPaths
from loft.records.page_classification import PageClassification
from loft.records.records import Item
from loft.records.rows_reading import RowsReading


def pages_pending(readings: BatchReadings, pages: list[str]) -> list[str]:
    """The batch's pages waiting in the "Check the rows" queue, in page order.

    A page waits when it has draft rows and no recorded row check — the derived
    `PageStatus.ROWS_PENDING` (`BatchReadings.page_status`). A page the read
    stage has not reached is the machine's, not a person's, and a page whose
    check is recorded has left the queue. The list, not a count: the portal's
    door opens the first one."""
    return [page for page in pages if readings.page_status(page) is PageStatus.ROWS_PENDING]


@dataclass(frozen=True)
class Readiness:
    """The documents past the row check: the fully ready and the partly ready."""

    fully: list[int]
    partly: list[int]


# lucidlint: ignore record-shape the boundary's page order: one page-name list per document
def document_readiness(pages_by_document: list[list[str]], readings: BatchReadings) -> Readiness:
    """The documents past the row check: ``(fully ready, partly ready)``.

    The transcription stage runs per page on checked rows, so a document with
    some pages checked can be tested page by page; confirming it as a whole
    still waits for every page (the surface refuses). A document whose pages
    were read under the old pipeline has no reading to check — it is in
    neither list, i.e. before the gate."""
    ready: list[int] = []
    partial: list[int] = []
    for index, pages in enumerate(pages_by_document):
        if not pages:
            continue
        passed = sum(
            readings.page_status(page) in (PageStatus.ROWS_ADJUSTED, PageStatus.TRANSCRIPTS_PROPOSED) for page in pages
        )
        if passed == len(pages):
            ready.append(index)
        elif passed:
            partial.append(index)
    return Readiness(ready, partial)


@dataclass(frozen=True)
class BatchReadings:
    """One batch's reading files on disk — the one place the ocr-guess
    path algebra lives. The read stage writes them, the review reads and
    corrects them, a rotation remaps them: they travel together, so they
    are one thing."""

    work_dir: Path
    batch_id: str

    @property
    def artefacts(self) -> BatchArtefacts:
        """The batch's stage layout — the one place it is written."""
        return BatchArtefacts(self.work_dir, self.batch_id)

    @property
    def guess_dir(self) -> Path:
        return self.artefacts.guess_dir

    def rows_path(self, page: str) -> Path:
        """The reading's rows file (the proposal)."""
        return self.artefacts.marker(page, "rows")

    def words_path(self, page: str) -> Path:
        """The reading's words (what the drawn-lines correction groups)."""
        return self.artefacts.marker(page, "words")

    def adjustments_path(self, page: str) -> Path:
        """The reviewer's drawn row lines."""
        return self.artefacts.adjustments(page)

    def adjusted_rows_path(self, page: str) -> Path:
        """The correction's rows (the wire contract)."""
        return self.artefacts.adjusted_rows(page)

    def printed_path(self, page: str) -> Path:
        """The page's direct-read marker — printed prose, or a form's structure."""
        return self.artefacts.direct_marker(page)

    def oriented_path(self, page: str) -> Path:
        """The oriented page image (the orient stage's marker)."""
        return self.artefacts.oriented(page)

    def checked(self, page: str) -> bool:
        """Whether the reviewer's row check is recorded — the drawn lines AND
        the rows they made. Both: a write that fails between the two leaves
        the check half-recorded, and the review refuses that state too."""
        return self.adjustments_path(page).is_file() and self.adjusted_rows_path(page).is_file()

    def page_status(self, page: str) -> PageStatus:
        """Where the page has got to, read from the artefacts that mark its
        stages (TECHSPEC §16.14.2's marker rule) rather than kept in a field
        that could go stale. `rows_draft` and `marks` are transient — the
        marks are never persisted and the draft rows are the reading's own
        write — so no page is ever read back in either."""
        if self.checked(page):
            return PageStatus.ROWS_ADJUSTED
        if self.printed_path(page).is_file():
            # the page's draft text exists (the printed read wrote it directly):
            # stage 5 is complete, and there are no rows to check — the marker
            # is checked before the rows path because such a page has none
            return PageStatus.TRANSCRIPTS_PROPOSED
        if self.rows_path(page).is_file():
            return PageStatus.ROWS_PENDING
        if self.words_path(page).is_file():
            return PageStatus.WORDS
        if self.oriented_path(page).is_file():
            return PageStatus.ORIENTED
        if self.classified(page):
            return PageStatus.CLASSIFIED
        return PageStatus.NEW

    def classified(self, page: str) -> bool:
        """Whether the categoriser has an entry for the page (classify.json) —
        the page's category is known, and no later stage has touched it yet."""
        store = PipelineStore(self.work_dir)
        rel = f"{self.batch_id}/classify.json"
        if not store.exists(rel):
            return False
        try:
            entries = json.loads(store.read_latest(rel))
        except (ValueError, OSError):
            return False
        return page in entries

    def rebuild_rotated_layout(
        self,
        reading: RowsReading | Layout,
        page: str,
        steps: int,
        image: Image.Image,
        rotated: Image.Image,
    ) -> Layout:
        """The strip-era reading's rotation: rotate the layout's detections
        in the PRE-turn frame (the stale boxes live in the pre-turn dims,
        not the current image's) and rebuild the layout at the rotated
        image's size, so the boxes never misalign with the pixels."""
        layout = _as_layout(reading)
        detections = rotate_detections(layout.detections(), steps, image.width, image.height)
        selfreport_path = self.artefacts.sidecar(page, ".selfreport.json")
        selfreport = (
            [UnsureWord.from_dict(entry) for entry in json.loads(selfreport_path.read_text(encoding="utf-8"))]
            if selfreport_path.exists()
            else None
        )
        vlm_text = "\n".join(line.text for line in layout.lines)
        rebuilt = build_layout(
            layout.page or page,
            rotated.width,
            rotated.height,
            vlm_text,
            detections,
            selfreport=selfreport,
        )
        rebuilt.lines.sort(key=lambda line: line.index)
        return rebuilt

    def load_reading(self, page: str, journal_path: Path, image_path: Path) -> RowsReading | Layout:
        """The page's reading for a rotate — the rows reading where one
        exists, else the strip-era layout — with any half-rotated crash
        completed FIRST. A rows recovery that is abandoned (an unreadable
        journal) REFUSES the rotate: the image's rotation is unknown, and
        a delta computed from the stale reading would silently misalign
        the boxes — the journal stays for the operator to resolve. A
        layout recovery abandons logged and the stale layout stands (the
        caller computes the delta from it)."""
        rows_path = self.rows_path(page)
        layout_path = self.artefacts.sidecar(page, Layout.SUFFIX)
        if rows_path.is_file():
            reading = RowsReading.from_dict(json.loads(rows_path.read_text(encoding="utf-8")))
            if journal_path.exists() and not _recover_crashed_rows(journal_path, reading, image_path, rows_path):
                raise ValueError(
                    f"rotation recovery failed: the journal {journal_path.name} is unreadable — "
                    "the reading may be misaligned with the image; resolve the journal before retrying"
                )
            return reading
        layout = load_layout_store(PipelineStore(self.work_dir), str(layout_path.relative_to(self.work_dir)))
        if journal_path.exists():
            layout = _recover_crashed_layout(
                journal_path, layout, layout_path, image_path, page, self.work_dir, self.batch_id
            )
        return layout


def _as_layout(reading: RowsReading | Layout) -> Layout:
    """A reading as the layout record the layout tools take — a rows reading
    carries the same lines, so the conversion loses nothing (its rotation and
    revision ride the layout's carried-through keys)."""
    return reading if isinstance(reading, Layout) else Layout.from_dict(reading.to_dict())


def _rotation_of(reading: RowsReading | Layout) -> int:
    """The rotation a reading records — the rows reading's own field, or the
    strip-era layout's carried-through wire key."""
    return reading.rotation if isinstance(reading, RowsReading) else int(reading.extra.get("rotation", 0))


logger = logging.getLogger(__name__)

BATCH_ID = re.compile(r"^[A-Za-z0-9-]+$")

# page names from boundaries.json become path segments in the drafts read —
# a safe RELATIVE path: one or more plain path segments, so a pile scanned
# into a dated subfolder (2026-08-17/page-01.jpg) is reviewable. The charset
# excludes every separator except "/", and the guard rejects "..", absolute
# paths and empty segments, so a hostile entry cannot read outside the batch.
# `~` is allowed: phone export duplicates arrive as "name~2.jpg" — the guard
# must not reject real scans.
_PAGE_NAME = re.compile(r"^(?:[A-Za-z0-9._~-]+/)*[A-Za-z0-9._~-]+$")


class Rotation:
    """The reviewer's orientation corrections: quarter turns of the page.
    Layouts record the cumulative rotation in degrees CW, so the recovery and
    delta arithmetic works in degrees."""

    FULL_DEGREES = 360
    QUARTER_DEGREES = 90
    QUARTERS_PER_TURN = FULL_DEGREES // QUARTER_DEGREES  # 4 quarter-turns per full rotation


class ConfirmationPayload:
    """The adopted batch's confirmation wire: the fields it must carry, and
    the shape an agreed document needs beyond them."""

    FIELDS = ("batch_id", "doc_index", "pages", "text", "status", "confirmed_at")

    @classmethod
    # lucidlint: ignore record-shape the frontend's confirmation JSON is validated then stored verbatim (#163)
    def validate(cls, payload: dict[str, Any]) -> dict[str, Any]:
        """The confirmation's required shape; raises ValueError with the reason."""
        missing = [field for field in cls.FIELDS if field not in payload]
        if missing:
            raise ValueError(f"confirmation missing fields: {missing}")
        if payload["status"] not in ("confirmed", "rejected"):
            raise ValueError(f"confirmation status must be confirmed|rejected, got {payload['status']!r}")
        if not isinstance(payload["pages"], list) or not payload["pages"]:
            raise ValueError("confirmation pages must be a non-empty list")
        # each name becomes a path segment in the drafts read: a name carrying a
        # separator or ".." would make /drafts refuse the whole batch
        bad = [page for page in payload["pages"] if not isinstance(page, str) or not safe_page_name(page)]
        if bad:
            raise ValueError(f"confirmation pages are not page names: {bad}")
        # doc_index becomes a registry boundary index and a file name — a float
        # (1e309 -> OverflowError) or bool would slip past the server's int()
        # and 500 instead of 400 (the receiver's "client errors are 4xx, never
        # 500" contract)
        doc_index = payload["doc_index"]
        if isinstance(doc_index, bool) or not isinstance(doc_index, int) or doc_index < 1:
            raise ValueError(f"confirmation doc_index must be a positive integer, got {doc_index!r}")
        cls._check_agreement(payload)
        return payload

    @staticmethod
    # lucidlint: ignore record-shape the same confirmation JSON, checked for an agreed document (#163)
    def _check_agreement(payload: dict[str, Any]) -> None:
        """What an AGREED document needs beyond the shape: its text and its own
        facts (a title and a date — an item cannot exist without them). A
        rejection carries none of them."""
        if payload["status"] == "confirmed":
            if not isinstance(payload["text"], str):
                raise ValueError("confirmation text must be a string")
            # the facts ride in one record: one parser, one validation, one
            # wire shape, wherever a document's facts are stated
            DocumentFacts.from_wire(payload).validate()


class PendingConfirmation(NamedTuple):
    """One confirmed output waiting for the backend: its id and its payload."""

    item_id: str
    payload: dict[str, Any]


class Outbox:
    """The frontend's catch-up backlog: confirmed outputs awaiting the backend.

    Append-only, atomic per item — a crash loses nothing that was added.
    The backend pulls ``pending()`` and the website marks them received.
    Item ids are validated (plain id chars only) — they become file names.
    """

    _ITEM_ID = re.compile(r"^[A-Za-z0-9-]+$")

    def __init__(self, directory: Path) -> None:
        self.directory: Path = directory

    # lucidlint: ignore record-shape the confirmation JSON stored verbatim in the outbox (#163)
    def add(self, payload: dict[str, Any]) -> str:
        ConfirmationPayload.validate(payload)
        self.directory.mkdir(parents=True, exist_ok=True)
        item_id = f"{datetime.now(UTC).strftime('%Y%m%d-%H%M%S-%f')}"
        atomic_write(self.directory / f"{item_id}.json", json.dumps(payload, ensure_ascii=False) + "\n")
        return item_id

    def pending(self) -> list[PendingConfirmation]:
        if not self.directory.is_dir():
            return []
        return [
            PendingConfirmation(path.stem, json.loads(path.read_text(encoding="utf-8")))
            for path in sorted(self.directory.glob("*.json"))
        ]

    def mark_received(self, item_ids: list[str]) -> None:
        for item_id in item_ids:
            if not self._ITEM_ID.match(item_id):
                raise ValueError(f"invalid outbox item id: {item_id!r}")  # path traversal guard
            (self.directory / f"{item_id}.json").unlink(missing_ok=True)


def _document_page_names(store: Any, document: Any) -> list[str]:
    """A live document's page names in reading order."""
    return [
        str(link.page_id).split("/", 1)[1] if "/" in str(link.page_id) else str(link.page_id)
        for link in store.documents.pages(document.document_id)
    ]


def _load_confirmation_record(
    archive: Archive,
    batch_id: str,
    document: Boundary,
    registry_dir: Path,
) -> Any:
    """The file record (None when the live document service is bound); sets
    the item this page set already became — the live rows or the registry
    boundary, never the work tree when the service is bound."""
    document_writes = archive.document_writes
    if document_writes is None:
        record = load_batch(batch_id, registry_dir)
        previous = next((boundary for boundary in record.boundaries or [] if boundary.pages == document.pages), None)
        document.item_id = previous.item_id if previous is not None else ""
        return record
    store = document_writes.store
    if store.batches.get(batch_id) is None:
        raise RegistryError(f"no registry record for batch {batch_id!r} — adopt it first")
    matched = next(
        (
            candidate
            for candidate in store.documents.for_batch(batch_id)
            if _document_page_names(store, candidate) == document.pages
        ),
        None,
    )
    document.item_id = str(matched.item_id or "") if matched is not None else ""
    return None


# The sync write seam's identity + optional dirs — a single call site,
def record_confirmation(
    batch_id: str,
    doc_index: int,
    document: Boundary,
    text: str | None,
    *,
    archive: Archive,
    title: str = "",
    date: str = "",
    date_precision: str = "",
    registry_dir: Path = LoftPaths.REGISTRY_DIR,
    actor: str = "import",
) -> str:
    """The backend's single write path for a reviewed document — shared by
    the CLI review gate and the sync receiver (TECHSPEC/04 §17.5).

    An agreed document becomes an archive item: the review's facts (title,
    date) mint it, or supersede the item the document already became
    (``document.item_id``), with the corrected text as the item's
    transcription. The registry's boundary records the item and the review's
    state (replace-by-pages, append) — the archive holds the agreed text, the
    registry holds which page set it came from. ``text=None`` records a
    rejection: nothing is minted and nothing is silently dropped. Returns the
    item id (empty for a rejection). The batch id is validated FIRST: it
    becomes a path segment, and no write precedes the guard."""
    if not BATCH_ID.match(batch_id):
        raise ValueError(f"invalid batch id: {batch_id!r}")
    # the facts are checked by the one record before anything is written — a
    # rejected confirmation must not leave a half-minted item behind
    if text is not None:
        DocumentFacts(title=title, date=date, date_precision=date_precision).validate()
    # load (and so validate the batch was adopted) BEFORE any write — an
    # unknown batch must fabricate nothing and raise RegistryError -> 4xx,
    # not leave a stray archive item behind. Bound to the live store, the
    # batch and the previous document are the rows, not the work tree.
    document_writes = archive.document_writes
    record = _load_confirmation_record(archive, batch_id, document, registry_dir)
    item_id = ""
    item = None
    if text is not None:
        item = archive.agree_document(
            title=title,
            date=date,
            date_precision=date_precision,
            text=text,
            item_id=document.item_id,
            actor=actor,
        )
        item_id = item.id
        document.item_id = item.id
        document.reviewed(Document.AGREED)
    else:
        document.reviewed(Document.REJECTED)
    if document_writes is not None:
        archive.confirm_document(
            batch_id,
            DocumentDecision(
                pages=tuple(document.pages),
                status=str(document.status),
                item=item,
                text=text,
                confirmed_at=document.confirmation.confirmed_at if document.confirmation else None,
            ),
            actor=actor,
        )
    else:
        boundaries = [b for b in record.boundaries or [] if b.pages != document.pages]
        boundaries.append(document)
        record.boundaries = boundaries
        atomic_write(
            record_path(batch_id, registry_dir), json.dumps(record.to_dict(), indent=1, ensure_ascii=False) + "\n"
        )
    return item_id


def agreed_text(archive: Archive, item: Item) -> str:
    """The agreed transcription the identification reads — the item's
    transcription content file, as its sidecar points at it."""
    asset = next((a for a in item.assets if a.kind == "transcription"), None)
    if asset is None:
        return ""
    return archive.read_content(item.id, asset.file) or ""


def identify_document(
    item_id: str,
    *,
    archive: Archive,
    client: ChatClient,
    knowledge: Knowledge,
) -> Identification:
    """The stage-7 pass for one agreed document: the model reads the
    transcription, every named person and place lands as a ref on the item
    (existing links kept, new ones proposed) and — when the archive does not
    already hold the record — as a proposed record in its identity table; the
    item's ``identified`` flag ends the pass. The proposals stage 8 reviews
    are the result.

    Raises ArchiveError for an unknown item or one with no transcription;
    the caller decides whether the pass may run again (a read item must
    never be re-read and its settled entities re-proposed)."""
    item = archive.get_item(item_id)
    if item is None:
        raise ArchiveError(f"no item {item_id}")
    text = agreed_text(archive, item)
    if not text.strip():
        raise ArchiveError(f"{item_id} has no transcription to identify")
    identification = identify(client, item=item, text=text, knowledge=knowledge)
    archive.record_identification(identification)
    return identification


# the review seam's functions all take the page's two path segments
# (batch_id, page) plus work_dir; the pair is one value in the domain and a
# PageRef would name it, but the server route and ~40 test call sites pin the
# two parameters — that value-object refactor is its own PR
# lucidlint: ignore latent-class the (batch_id, page) pair is the page functions' signature; PageRef is its own PR
def apply_row_adjustments(
    batch_id: str,
    page: str,
    adjustments: RowAdjustments,
    work_dir: Path,
    *,
    registry_dir: Path = LoftPaths.REGISTRY_DIR,
    archive: Archive | None = None,
    actor: str = "review",
) -> RowCorrection:
    """The reviewer's drawn row lines -> the page's rows
    (`rows.adjust` over the words the read stage persisted, each with
    its own reading line, so an incomplete set of lines merges with the
    draft rows), persisted beside the reading:

    - ``<page>.row-adjustments.json`` — the drawn lines, as drawn;
    - ``<page>.rows-adjusted.json`` — the correction's rows, the artefact
      `Rows.to_dict` writes.

    The batch goes back in the worker's queue: the corrected rows have no text
    yet, and the worker's next pass reads them into the page's reading (the
    proposed-transcripts stage) — the server never contacts the worker. A
    check with no lines ("rows are right") writes the same two files and
    requeues nothing: there is nothing to re-read.

    The same traces are validated (`Rows.validate`) in the same pass, so the
    answer can name a drawing that caught no writing or a word it left out.

    A page whose words were never persisted (read before the read stage
    wrote them) cannot be corrected — ValueError, never a silent empty
    build.

    From B4a a bound archive records the drawn lines as one `Change` and the
    compatibility exporter writes the two files from the stored blobs; the
    build above stays the answer's source, so the response and the file agree.
    """
    if not BATCH_ID.match(batch_id) or not safe_page_name(page):
        raise ValueError("invalid batch or page name")
    page_id = page_id_of(batch_id, page)
    page_writes = archive.page_writes if archive is not None else None
    if page_writes is not None:
        pages = page_writes.store.pages
        if pages.get(page_id) is None:
            raise NotFound(f"no page {page_id}")
        reading = pages.reading_blob(page_id)
        if reading is None:
            raise ValueError(f"no reading for {page} — the read stage must run first")
        words = tuple(reading.words)
        if not words:
            raise ValueError(f"no words for {page} — re-read the page, then draw its rows")
    else:
        readings = BatchReadings(work_dir, batch_id)
        rows_path = readings.rows_path(page)
        words_path = readings.words_path(page)
        if not rows_path.is_file():
            raise ValueError(f"no reading for {page} — the read stage must run first")
        if not words_path.is_file():
            raise ValueError(f"no words for {page} — re-read the page, then draw its rows")
        raw_words = json.loads(words_path.read_text(encoding="utf-8"))
        words = tuple(Words.from_dict(raw_words))
        raw_reading = json.loads(rows_path.read_text(encoding="utf-8"))
        reading = RowsReading.from_dict(raw_reading)
    traces = Traces(
        words=words,
        adjustments=adjustments,
        page_size=PageSize(reading.width, reading.height),
    )
    builder = Rows.from_traces(traces)
    rows = builder.adjust(adjustments)
    violations = tuple(builder.validate(traces))
    adjustments_json = json.dumps(adjustments.to_dict(), ensure_ascii=False, indent=1)
    if archive is not None and archive.page_writes is not None:
        archive.correct_page_rows(page_id, (adjustments_json + "\n").encode("utf-8"), actor=actor)
    else:
        readings = BatchReadings(work_dir, batch_id)
        atomic_write(readings.adjustments_path(page), adjustments_json + "\n")
        atomic_write(
            readings.adjusted_rows_path(page), json.dumps(Rows.to_dict(rows), ensure_ascii=False, indent=1) + "\n"
        )
    if adjustments.lines:
        if page_writes is not None:
            BoundariesCompatibility(page_writes.store, work_dir, registry_dir).write_status(
                batch_id, BatchRecord.STATUS_PENDING
            )
        else:
            _ = set_status(batch_id, BatchRecord.STATUS_PENDING, registry_dir)
    return RowCorrection(rows=rows, violations=violations, tints=row_tints(rows))


def safe_page_name(page: str) -> bool:
    """A page name that is a safe relative path (charset excludes every
    separator except "/"; no absolute path, no "..") — the drafts read and the
    review surface's image route share this one guard (defense-in-depth). A
    pile scanned into a dated subfolder keeps its relative page names."""
    return bool(_PAGE_NAME.match(page)) and ".." not in page


@dataclass(frozen=True)
class PageReviewState:
    """A batch's persisted per-page review data: the reviewer's drawn
    corrections, the validated reading layouts, and the tints the row screen
    paints, each keyed by page."""

    layouts: dict[str, Any]
    layout_errors: dict[str, Any]
    adjustments: dict[str, Any]
    adjusted_rows: dict[str, Any]
    tints: dict[str, list[RowTint]]


def _page_review_state(readings: BatchReadings, pages: list[str]) -> PageReviewState:
    """The review surface's persisted per-page state. The reviewer's
    corrections are the drawn lines and the rows they made — a reopened
    page shows what was drawn and the correction, not the proposal it
    replaced. The page's layout is the rows reading where one exists,
    else the strip-era layout.json — validated BEFORE serving (fail-fast: a
    degenerate or out-of-image box must never reach the
    review surface — the page gets no layout, its text still shows, and
    a loud marker instead of wrong boxes).

    The tints are the rows the screen shows, as `RowTint` records: the
    correction's rows when one was drawn, else the reading's rows. The screen
    paints those rectangles; it never re-derives the colour or the geometry."""
    layouts: dict[str, Any] = {}
    layout_errors: dict[str, Any] = {}
    adjustments: dict[str, Any] = {}
    adjusted_rows: dict[str, Any] = {}
    tints: dict[str, list[RowTint]] = {}
    for page in pages:
        drawn_path = readings.adjustments_path(page)
        corrected_path = readings.adjusted_rows_path(page)
        if drawn_path.exists() and corrected_path.exists():
            adjustments[page] = json.loads(drawn_path.read_text(encoding="utf-8"))
            adjusted_rows[page] = json.loads(corrected_path.read_text(encoding="utf-8"))
        rows_path = readings.rows_path(page)
        if rows_path.exists():
            # the reading's layout — the object-model Phase-1 source;
            # already the shape the review surface consumes
            layouts[page] = json.loads(rows_path.read_text(encoding="utf-8"))
            corrected = Rows.from_dict(adjusted_rows[page]) if page in adjusted_rows else None
            tints[page] = _page_tints(readings.words_path(page), RowsReading.from_dict(layouts[page]), corrected)
            continue
        # strip-era fallback: batches read before the rows redirect
        # keep their layout.json, still validated before serving
        layout_path = readings.artefacts.sidecar(page, Layout.SUFFIX)
        if not layout_path.exists():
            continue
        layout = load_layout_store(PipelineStore(readings.work_dir), str(layout_path.relative_to(readings.work_dir)))
        violations = layout.validate()
        if violations:
            layout_errors[page] = violations
            continue
        layouts[page] = layout.to_dict()
    return PageReviewState(
        layouts=layouts,
        layout_errors=layout_errors,
        adjustments=adjustments,
        adjusted_rows=adjusted_rows,
        tints=tints,
    )


def _page_tints(words_path: Path, reading: RowsReading, corrected: list[Row] | None) -> list[RowTint]:
    """The tints the row screen paints for one page: the correction's rows
    when one was drawn, else the machine's rows built from the page's own
    words. A page with no persisted words has no tints — its note says why."""
    if corrected is not None:
        return row_tints(corrected)
    if not words_path.exists():
        return []
    words = Words.from_dict(json.loads(words_path.read_text(encoding="utf-8")))
    rows = Rows.from_words(list(words), PageSize(reading.width, reading.height)).rows()
    return row_tints(rows)


# lucidlint: ignore record-shape the sync draft_payloads wire
def draft_payloads(batch_id: str, work_dir: Path) -> list[dict[str, Any]]:
    """The machine drafts the review surface reads: per-page guessed texts
    + the document boundaries + the per-page layout (TECHSPEC §16.16:
    line boxes + per-word confidence, when the layout pass has run), for
    one batch. The batch id is validated (it becomes a path segment —
    traversal guard)."""
    if not BATCH_ID.match(batch_id):
        raise ValueError(f"invalid batch id: {batch_id!r}")
    readings = BatchReadings(work_dir, batch_id)
    boundaries_path = BatchArtefacts(work_dir, batch_id).boundaries
    if not boundaries_path.exists():
        return []
    # the registry's own boundary records: the document's artefact fields plus
    # the transport's keys, which the drafts payload carries through as they are
    entries: list[dict[str, Any]] = json.loads(boundaries_path.read_text(encoding="utf-8"))
    drafts: list[dict[str, Any]] = []
    for boundary in (Boundary.from_dict(entry) for entry in entries):
        pages = boundary.pages
        for page in pages:
            if not safe_page_name(page):
                raise ValueError(f"unsafe page name in boundaries: {page!r}")
        texts = {
            page: readings.artefacts.text(page).read_text(encoding="utf-8")
            for page in pages
            if readings.artefacts.text(page).exists()
        }
        state = _page_review_state(readings, pages)
        # the orientations the pipeline already read on each page (VR15): the
        # distinct per-line orientations from the layout.
        # The reviewer's rotate to a covered orientation is view-only — no
        # queued re-read. A page with a layout but no per-line orientations
        # was read at the image's upright (0); a page with no layout has
        # nothing covered (any rotate queues the old path).
        orientations = {
            page: sorted({int(line.get("orientation", 0)) for line in state.layouts[page].get("lines", [])})
            for page in pages
            if page in state.layouts
        }
        drafts.append(
            {
                "batch_id": batch_id,
                "pages": pages,
                "texts": texts,
                "layouts": state.layouts,
                "layout_errors": state.layout_errors,
                "orientations": orientations,
                "row_adjustments": state.adjustments,
                "adjusted_rows": state.adjusted_rows,
                "tints": {page: [tint.to_dict() for tint in tints] for page, tints in state.tints.items()},
                **boundary.to_dict(),
            }
        )
    return drafts


def _recover_crashed_layout(
    journal_path: Path,
    layout: Layout,
    layout_path: Path,
    image_path: Path,
    page: str,
    work_dir: Path,
    batch_id: str,
) -> Layout:
    """Complete a half-rotated crash from the journal — rebuild the layout to
    the recorded intent so the boxes never silently misalign. An unreadable
    journal abandons recovery (logged) and the stale layout stands; the
    caller computes the delta from it."""
    try:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
        intended = int(journal.get("rotation", 0)) % Rotation.FULL_DEGREES
        stale = int(journal.get("from", 0)) % Rotation.FULL_DEGREES
        if int(layout.extra.get("rotation", 0)) % Rotation.FULL_DEGREES == stale:
            swapped = journal.get("swapped")
            if swapped is None:
                image = ImageOps.exif_transpose(Image.open(image_path))
                swapped = image.width != layout.width or image.height != layout.height
            if not swapped:
                # the crash happened BEFORE the image swap — the layout is
                # still consistent with the current image
                journal_path.unlink(missing_ok=True)
            else:
                # the image IS rotated — recover the layout to the intent
                image = ImageOps.exif_transpose(Image.open(image_path))
                recovery = (intended - stale) % Rotation.FULL_DEGREES
                if recovery:
                    steps = recovery // Rotation.QUARTER_DEGREES
                    # the stale boxes live in the PRE-turn frame — rotate
                    # them by the STALE LAYOUT's recorded dims, not the
                    # current image's
                    detections = rotate_detections(
                        layout.detections(),
                        steps,
                        int(layout.width or image.width),
                        int(layout.height or image.height),
                    )
                    vlm_text = "\n".join(line.text for line in layout.lines)
                    selfreport_path = BatchReadings(work_dir, batch_id).artefacts.marker(page, "selfreport")
                    selfreport = (
                        [UnsureWord.from_dict(entry) for entry in json.loads(selfreport_path.read_text())]
                        if selfreport_path.exists()
                        else None
                    )
                    layout = build_layout(
                        layout.page or page,
                        image.width,
                        image.height,
                        vlm_text,
                        detections,
                        selfreport=selfreport,
                    )
                    layout.extra["rotation"] = intended
                    layout.write_store(PipelineStore(work_dir), str(layout_path.relative_to(work_dir)))
    except (OSError, json.JSONDecodeError, ValueError) as e:
        logger.warning("sync: unreadable rotation journal %s — recovery abandoned: %s", journal_path, e)
        journal_path.unlink(missing_ok=True)
        return layout
    return layout


def _recover_crashed_rows(
    journal_path: Path,
    rows: RowsReading,
    image_path: Path,
    rows_path: Path,
) -> bool:
    """Complete a half-rotated crash for a rows reading: advance the rows'
    boxes to the journal's recorded intent so they never silently
    misalign with the rotated image, and PERSIST the recovered reading.
    The journal's ``swapped`` flag (flipped after the image swap) tells
    whether the image moved — reliable at every angle, including 180°,
    where the dimensions never change. A legacy journal without the flag
    falls back to the dimensions heuristic. Returns True when the journal
    was resolved (the rows are consistent with the current image); False
    when it was unreadable and recovery is abandoned — the caller must
    NOT proceed, because the image's actual rotation is unknown and a
    delta computed from the stale rows would silently misalign them."""
    try:
        journal = json.loads(journal_path.read_text(encoding="utf-8"))
        intended = int(journal.get("rotation", 0)) % Rotation.FULL_DEGREES
        stale = int(journal.get("from", 0)) % Rotation.FULL_DEGREES
        if rows.rotation % Rotation.FULL_DEGREES != stale:
            return True
        swapped = journal.get("swapped")
        if swapped is None:
            image = ImageOps.exif_transpose(Image.open(image_path))
            swapped = image.width != rows.width or image.height != rows.height
        if not swapped:
            # the crash happened BEFORE the image swap — the rows are
            # still consistent with the current image
            journal_path.unlink(missing_ok=True)
            return True
        recovery = (intended - stale) % Rotation.FULL_DEGREES
        steps = recovery // Rotation.QUARTER_DEGREES
        width, height = rows.width, rows.height
        for _ in range(steps):
            for line in rows.lines:
                x0, y0, x1, y1 = line["box"]
                line["box"] = [height - y1, x0, height - y0, x1]
            width, height = height, width
        rows.rotation = intended
        atomic_write(rows_path, json.dumps(rows.to_dict(), ensure_ascii=False, indent=1) + "\n")
        journal_path.unlink(missing_ok=True)
        return True
    except (OSError, json.JSONDecodeError, ValueError) as e:
        logger.warning("sync: unreadable rotation journal %s — recovery abandoned: %s", journal_path, e)
        # the journal STAYS: the image's rotation is unknown, so any later
        # rotate must fail again rather than silently misalign from the
        # stale rows; the operator resolves the journal first
        return False


def _rotate_rows_reading(
    reading: RowsReading,
    words_path: Path,
    steps: int,
    image: Image.Image,
    *,
    stored_words: Words | None = None,
) -> Words | None:
    """Rotate the rows reading one quarter-turn per step in the reading's
    recorded frame: the line boxes — and the words' coordinates, when the
    words sidecar was persisted — remap by (x, y) -> (height - y, x), and
    the measured waistline/baseline become the rotated box's own edges,
    keeping the reading-order rule (rows.adjust's rule B) in the new
    frame. Returns the rotated words for the caller's atomic write."""
    width, height = reading.width, reading.height
    if stored_words is not None:
        words = Words(list(stored_words))
    else:
        words = Words.from_dict(json.loads(words_path.read_text(encoding="utf-8"))) if words_path.is_file() else None
    for _ in range(steps):
        lines: list[dict[str, Any]] = []
        for line in reading.lines:
            x0, y0, x1, y1 = line["box"]
            line["box"] = [height - y1, x0, height - y0, x1]
            lines.append(line)
        reading.lines = lines
        if words is not None:
            for word in words:
                x0, y0, x1, y1 = word.x0, word.y0, word.x1, word.y1
                word.rect = Rectangle(x0=height - y1, y0=x0, x1=height - y0, y1=x1)
                # the measured baseline/waistline are horizontals now
                # vertical: the rotated box's own edges keep the reading
                # order rule (rows.adjust's rule B) in the new frame
                word.waistline, word.baseline = word.y0, word.y1
        width, height = height, width
    return words


@dataclass(frozen=True)
class RotationNote:
    """The rotate journal's note: the angle, the new rotation and whether the
    image has been swapped yet."""

    from_: int
    rotation: int
    swapped: bool

    def to_dict(self) -> dict[str, Any]:
        # The rotate journal's key is ``from`` (the angle the page turned from),
        # and every reader of the journal — including crash recovery — reads that
        # spelling. ``from`` is a Python keyword, so no field can spell it; the
        # alias is the journal's contract, not a name the record could drop.
        # lucidlint: ignore record-shape the journal's key "from" is a keyword — from_ is the field (#143)
        return {"from": self.from_, "rotation": self.rotation, "swapped": self.swapped}


def _rotate_reading(
    work_dir: Path,
    batch_id: str,
    page: str,
    journal_path: Path,
    page_writes: Any | None,
) -> RowsReading | Layout:
    """The page's current reading for a rotate: the live blob when the store
    is bound (no journal recovery on the bound path), else the work tree."""
    readings = BatchReadings(work_dir, batch_id)
    if page_writes is not None and not journal_path.exists():
        page_id = page_id_of(batch_id, page)
        live_page = page_writes.store.pages.get(page_id)
        live_reading = page_writes.store.pages.reading_blob(page_id) if live_page is not None else None
        if live_reading is None:
            raise ValueError(f"no reading for {page} — the read stage must run before a rotate")
        return live_reading
    rows_path = readings.rows_path(page)
    layout_path = readings.artefacts.sidecar(page, ".layout.json")
    if not rows_path.is_file() and not layout_path.is_file():
        raise ValueError(f"no reading for {page} — the read stage must run before a rotate")
    return readings.load_reading(page, journal_path, readings.artefacts.oriented(page))


def _stored_rotation_words(reading: RowsReading | Layout, page_writes: Any | None) -> Words | None:
    """The bounded path's words live in the reading blob; the work-tree path
    reads them from its words file."""
    if page_writes is not None and isinstance(reading, RowsReading):
        return Words(list(reading.words))
    return None


# lucidlint: ignore latent-class the rotate helpers take the bound store as one argument; PageRef is its own PR
def rotate_page(batch_id: str, page: str, quarters: int, work_dir: Path, *, archive: Archive | None = None) -> bool:
    if not BATCH_ID.match(batch_id) or not safe_page_name(page):
        raise ValueError("invalid batch or page name")
    quarters = int(quarters) % Rotation.QUARTERS_PER_TURN
    readings = BatchReadings(work_dir, batch_id)
    image_path = readings.artefacts.oriented(page)
    rows_path = readings.rows_path(page)
    layout_path = readings.artefacts.sidecar(page, ".layout.json")
    if not image_path.is_file():
        raise ValueError(f"no such page: {page}")
    journal_path = readings.artefacts.oriented_dir / f"{Path(page).stem}.rotate.json"
    page_writes = archive.page_writes if archive is not None else None
    reading = _rotate_reading(work_dir, batch_id, page, journal_path, page_writes)
    stored_words = _stored_rotation_words(reading, page_writes)
    current = _rotation_of(reading) % Rotation.FULL_DEGREES
    words: Words | None = None
    delta = (quarters * Rotation.QUARTER_DEGREES - current) % Rotation.FULL_DEGREES
    if delta == 0:
        journal_path.unlink(missing_ok=True)
        return False
    steps = delta // Rotation.QUARTER_DEGREES
    image = ImageOps.exif_transpose(Image.open(image_path))
    rotated = image.rotate(-Rotation.QUARTER_DEGREES * steps, expand=True)  # clockwise
    rotated.info.pop("exif", None)
    words_path = readings.words_path(page)
    if isinstance(reading, RowsReading):
        words = _rotate_rows_reading(reading, words_path, steps, image, stored_words=stored_words)
        reading.width, reading.height = rotated.width, rotated.height
        reading.rotation = (current + delta) % Rotation.FULL_DEGREES
    else:
        reading = readings.rebuild_rotated_layout(reading, page, steps, image, rotated)
        reading.extra["rotation"] = (current + delta) % Rotation.FULL_DEGREES
    tmp = image_path.with_name(image_path.name + ".tmp")
    rotated.save(tmp, format=image.format or "JPEG")
    # the journal lands BEFORE the image swap with swapped:false — a crash
    # here leaves the image unrotated and the rows consistent. After the
    # swap the flag flips to true BEFORE the reading write, so a crash
    # between the two is recoverable at every angle (the flag, not the
    # dimensions, says whether the image moved — dimensions are blind at
    # 180°).
    atomic_write(
        journal_path,
        json.dumps(RotationNote(current, _rotation_of(reading), swapped=False).to_dict(), ensure_ascii=False) + "\n",
    )
    tmp.replace(image_path)
    atomic_write(
        journal_path,
        json.dumps(RotationNote(current, _rotation_of(reading), swapped=True).to_dict(), ensure_ascii=False) + "\n",
    )
    if isinstance(reading, RowsReading):
        if archive is not None and archive.page_writes is not None:
            # B4b: the page's applied orientation and the remapped reading are
            # one change; the exporter writes the reading and words the review
            # surface and the worker read
            if words is not None:
                reading.words = tuple(words)
            archive.rotate_page(page_id_of(batch_id, page), reading.rotation, reading, actor="pipeline")
        else:
            atomic_write(rows_path, json.dumps(reading.to_dict(), ensure_ascii=False, indent=1) + "\n")
            if words is not None:
                atomic_write(words_path, json.dumps(words.to_dict(), ensure_ascii=False, indent=1) + "\n")
    else:
        reading.write_store(PipelineStore(work_dir), str(layout_path.relative_to(work_dir)))
    # the reviewer's drawn lines (and the rows they made) describe boxes in the
    # PRE-turn frame: after a rotation they no longer sit on the writing, so
    # the turn drops them and the fresh read proposes the rows again
    artefacts = BatchArtefacts(work_dir, batch_id)
    artefacts.adjustments(page).unlink(missing_ok=True)
    artefacts.adjusted_rows(page).unlink(missing_ok=True)
    journal_path.unlink(missing_ok=True)
    return True


def _job_state_path(batch_id: str, work_dir: Path) -> Path:
    return BatchArtefacts(work_dir, batch_id).jobs_path


def _job_state_files(work_dir: Path) -> list[Path]:
    """Every batch's job-state file, found through the artefact layout — the
    path is the class's, never spelled here."""
    return sorted(
        path
        for batch in work_dir.iterdir()
        if batch.is_dir() and (path := BatchArtefacts(work_dir, batch.name).jobs_path).exists()
    )


class JobState(StrEnum):
    """The re-read states the review surface polls: a re-read running, or the
    last one failed. Anything else is not a state the surface acts on."""

    TRANSCRIBING = "transcribing"
    FAILED = "failed"


@dataclass(frozen=True)
class PageJobState:
    """One page's re-read state and the moment it was recorded.

    The moment is part of the record: it is what decides whether the state
    still speaks about the page's text (`page_job_state`)."""

    state: JobState
    at: float

    def to_dict(self) -> dict[str, Any]:
        return {"state": self.state.value, "at": self.at}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> PageJobState | None:
        """The record `to_dict` writes, or None when it names no known state.
        A bare state string is read by `page_job_state`, never here."""
        try:
            at = raw.get("at")
            return cls(JobState(raw.get("state")), float(at) if isinstance(at, (int, float)) else 0.0)
        except ValueError:
            return None


def _page_reading_time(work_dir: Path, batch_id: str, page: str) -> float:
    """When the page's current reading was written; 0 when it has none."""
    artefacts = BatchArtefacts(work_dir, batch_id)
    times = [path.stat().st_mtime for path in artefacts.read_receipts(page) if path.exists()]
    return max(times, default=0.0)


# one page's state per page name: the file's whole content, named
type PageJobRecords = dict[str, PageJobState]


def _job_records(path: Path) -> PageJobRecords:
    """The file's states as records.

    A reader sees records only. A file still holding the bare state string is
    converted once by `migrate_job_states`, which is the only code that knows
    that shape — so no reader keeps it alive."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}  # no file is no state — the caller's normal case
    except (ValueError, OSError) as error:
        # a corrupt or unreadable state file must not read as "nothing wrong":
        # it is quarantined under a name an operator can find, and the next
        # write starts from a clean file rather than overwriting the evidence
        logger.error(f"the page job state {path} is unreadable ({error}) — quarantined")
        with suppress(OSError):
            path.replace(path.with_name(path.name + ".corrupt"))
        return {}
    if not isinstance(raw, dict):
        return {}
    records: PageJobRecords = {}
    for page, entry in raw.items():
        if not isinstance(entry, dict):
            continue  # a bare state string is the migration's shape, never a reader's
        record = PageJobState.from_dict(entry)
        if record is not None:
            records[page] = record
    return records


def _write_job_records(path: Path, records: PageJobRecords) -> None:
    """The one writer: a file never holds a bare state again."""
    if not records:
        path.unlink(missing_ok=True)
        return
    atomic_write(path, json.dumps({page: record.to_dict() for page, record in records.items()}, indent=1) + "\n")


def page_job_state(batch_id: str, work_dir: Path) -> dict[str, str]:
    """The pages whose re-read is running, or whose last one failed.

    A state speaks about the text it produced, so it is only reported while it
    is NEWER than that text: a state older than the page's reading cannot say
    the reading is stale, and a failure that a later read has superseded must
    not keep warning about text it never produced."""
    path = _job_state_path(batch_id, work_dir)
    if not path.exists():
        return {}
    live: dict[str, str] = {}
    for page, record in _job_records(path).items():
        if record.at < _page_reading_time(work_dir, batch_id, page):
            continue
        live[page] = record.state.value
    return live


def set_page_job(batch_id: str, page: str, state: str | None, work_dir: Path) -> None:
    """Record or clear a page's reprocess state (atomic — the payload reads
    it live). Each state carries the moment it was set: that is what decides
    whether it still speaks about the page's text (see `page_job_state`)."""
    path = _job_state_path(batch_id, work_dir)
    records = _job_records(path)
    if state is None:
        records.pop(page, None)
    else:
        records[page] = PageJobState(JobState(state), time.time())
    _write_job_records(path, records)


def migrate_job_states(work_dir: Path) -> None:
    """Rewrite a `.jobs.json` written before states carried their moment.

    Run once at startup: the old file held a bare state string, the record now
    carries `at`. The file's own mtime is the moment those states were written.
    Migration is a one-off; leaving the conversion in the reader would keep the
    old shape alive forever (docs/coding-standards.md: no backward-compat
    shims)."""
    for jobs_path in _job_state_files(work_dir):
        try:
            raw = json.loads(jobs_path.read_text(encoding="utf-8"))
            written = jobs_path.stat().st_mtime
        except (ValueError, OSError) as error:
            # the migration cannot convert what it cannot read; the reader
            # quarantines it, and the operator must see why it was skipped
            logger.warning("job-state migration: %s is unreadable (%s) — left for the reader", jobs_path, error)
            continue
        if not isinstance(raw, dict) or not any(isinstance(entry, str) for entry in raw.values()):
            continue
        # the old shape is converted here, once, so no reader has to know it
        records: PageJobRecords = {}
        for page, entry in raw.items():
            if isinstance(entry, str):
                try:
                    records[page] = PageJobState(JobState(entry), written)
                except ValueError:
                    continue
            elif isinstance(entry, dict):
                record = PageJobState.from_dict(entry)
                if record is not None:
                    records[page] = record
        _write_job_records(jobs_path, records)


def demote_stale_jobs(work_dir: Path) -> None:
    """A server restart kills the reprocess threads mid-flight — any page
    left "transcribing" never got its re-read (its text is stale), so it
    demotes to "failed": the warning shows, never a silent half-done page."""
    for jobs_path in _job_state_files(work_dir):
        batch_id = jobs_path.parent.parent.name
        for page, state in page_job_state(batch_id, work_dir).items():
            if state == "transcribing":
                set_page_job(batch_id, page, "failed", work_dir)


def _write_multi_sidecar(
    page: str,
    image_path: Path,
    raw_dir: Path,
    text: str,
    orientation_report_fn: Callable[[Path, str], dict[str, Any]] | None,
) -> None:
    """The reviewer's rotate signals the first pass missed an orientation
    — re-run the report on the corrected image, locating the freshly
    re-read transcription; a multi-direction report writes the sidecar the
    layout stage reads (the per-line boxes + orientations, keyed to the
    text's line numbers)."""
    report_fn = orientation_report_fn if orientation_report_fn is not None else orientation_report
    report = report_fn(image_path, text)
    degrees = OrientationReport.from_dict(report).right_angles() if isinstance(report, dict) else set()
    if len(degrees) >= 2:
        atomic_write(
            raw_dir / f"{Path(page).stem}.orientation.json",
            json.dumps(report, ensure_ascii=False) + "\n",
        )


def _restore_rotation(rows_path: Path, rotation: int) -> None:
    """Carry the page's recorded rotation onto the fresh row reading (the read
    step does not record one; the review's overlay uses it)."""
    if not rotation or not rows_path.is_file():
        return
    rows = json.loads(rows_path.read_text(encoding="utf-8"))
    rows["rotation"] = rotation
    atomic_write(rows_path, json.dumps(rows, ensure_ascii=False, indent=1) + "\n")


def _batch_run(
    batch_id: str,
    work_dir: Path,
    *,
    registry_dir: Path | None,
    archive_dir: Path | None,
) -> Any:
    """The read step's runtime for one page. Imported here because
    `pipeline.chain` imports this module for BatchReadings — a top-level import
    would be a cycle."""
    # lucidlint: ignore inline-import the cycle breaker: chain imports sync for BatchReadings
    from loft.pipeline.chain import BatchRun

    return BatchRun(
        batch_id,
        work_dir=work_dir,
        registry_dir=registry_dir or LoftPaths.REGISTRY_DIR,
        archive_dir=archive_dir or LoftPaths.ARCHIVE_DIR,
    )


def _reread_page(
    run: Any,
    artefacts: BatchArtefacts,
    page: str,
    *,
    transcribe: Any,
    rows_text: Callable[[Path, Path], RowTexts] | None,
    reading: Callable[[Any], Any] | None,
) -> None:
    """Delete the page's read receipts and run the batch's own read for it.

    The page's image has not moved (a rotation drops the drawn lines itself),
    so the reviewer's correction stays: the read stage re-applies it
    (`_pending_correction`), and the re-read is of the corrected rows — a retry
    after a model failure must not throw the reviewer's work away."""
    rows_path = artefacts.marker(page, "rows")
    rotation = 0
    if rows_path.is_file():
        rotation = int(json.loads(rows_path.read_text(encoding="utf-8")).get("rotation", 0))
    for receipt in artefacts.read_receipts(page):
        receipt.unlink(missing_ok=True)
    for suffix in (".selfreport.json", ".vlm.json", ".orientation.json"):
        artefacts.sidecar(page, suffix).unlink(missing_ok=True)
    route = PageClassification.read_route(classification_of(artefacts).get(page, {}))
    if route == "direct":
        run.printed_pages([page], _transcribe=transcribe or printed_transcript, provisional_boundary=False)
    elif route == "structured":
        run.structured_pages([page], _transcribe=transcribe or structured_transcript, provisional_boundary=False)
    elif route == "rows":
        # the cycle breaker, again: the row read's default reader lives in chain
        # lucidlint: ignore inline-import the cycle breaker: chain imports sync for BatchReadings
        from loft.pipeline.chain import reading_for_page, row_transcripts

        run.read_pages(
            [page],
            _reading=reading or reading_for_page,
            _rows_text=rows_text or row_transcripts,
        )
        _restore_rotation(rows_path, rotation)


@dataclass(frozen=True)
class _PageImage:
    """A page and its oriented image — the pair the sidecar writers need."""

    page: str
    image_path: Path


def _write_page_sidecars(
    artefacts: BatchArtefacts,
    image: _PageImage,
    *,
    selfreport: Callable[..., list[UnsureWord]] | None,
    orientation_report_fn: Callable[[Path, str], dict[str, Any]] | None,
    people: list[str] | None,
    places: list[str] | None,
) -> None:
    """The review surface's per-page sidecars, from the new text."""
    new_text = artefacts.text(image.page).read_text(encoding="utf-8")
    report = (
        selfreport(image.image_path, new_text, people=people, places=places)
        if selfreport
        else selfreport_words(image.image_path, new_text, people=people, places=places)
    )
    atomic_write(
        artefacts.marker(image.page, "selfreport"),
        json.dumps([word.to_dict() for word in report], ensure_ascii=False, indent=1) + "\n",
    )
    # a multi-direction orientation report writes the sidecar the review reads
    _write_multi_sidecar(image.page, image.image_path, artefacts.guess_dir, new_text, orientation_report_fn)


def reprocess_page_transcription(
    batch_id: str,
    page: str,
    work_dir: Path,
    *,
    registry_dir: Path | None = None,
    archive_dir: Path | None = None,
    transcribe: Any = None,
    rows_text: Callable[[Path, Path], RowTexts] | None = None,
    reading: Callable[[Any], Any] | None = None,
    selfreport: Callable[..., list[UnsureWord]] | None = None,
    orientation_report_fn: Callable[[Path, str], dict[str, Any]] | None = None,
    people: list[str] | None = None,
    places: list[str] | None = None,
    label: str | None = None,
    set_job: Callable[[str | None], None] | None = None,
) -> None:
    """Re-read one page from its CORRECTED image after a rotation.

    The re-read is a re-read: the page's read receipts are deleted, then the
    SAME read step the batch uses runs for the page, chosen by its category
    (printed → the direct read, a form → the structured read, handwriting →
    the row read). The self-report and the multi-direction orientation sidecar
    the review surface reads are refreshed from the new text, and the page's
    recorded rotation is carried onto the fresh row reading.

    Runs as the backend's async job; the page's job state marks it while it
    runs. ``transcribe``/``rows_text``/``selfreport``/``orientation_report_fn``
    are the injectable seams; ``set_job`` is the job-state seam (the live
    store when bound, the old file otherwise). On failure the page is marked
    "failed" — the stale text stays visible with the warning, never a silent
    wrong answer."""
    if not BATCH_ID.match(batch_id) or not safe_page_name(page):
        raise ValueError("invalid batch or page name")

    def mark(state: str | None) -> None:
        """Record the page's job state — the live store's seam when bound, the
        old work file otherwise."""
        if set_job is not None:
            set_job(state)
        else:
            set_page_job(batch_id, page, state, work_dir)

    artefacts = BatchArtefacts(work_dir, batch_id)
    image_path = artefacts.oriented(page)
    if not image_path.is_file():
        raise ValueError(f"no such page: {page}")
    try:
        run = _batch_run(batch_id, work_dir, registry_dir=registry_dir, archive_dir=archive_dir)
        _reread_page(run, artefacts, page, transcribe=transcribe, rows_text=rows_text, reading=reading)
        _write_page_sidecars(
            artefacts,
            _PageImage(page, image_path),
            selfreport=selfreport,
            orientation_report_fn=orientation_report_fn,
            people=people,
            places=places,
        )
        mark(None)
    # the stage's terminal boundary — mark failed on ANY error, then re-raise
    except Exception:
        mark("failed")
        raise
