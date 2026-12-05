"""The pages collection — the page's image, reading, rows and correction.

TECHSPEC/08 §19.4: `store.pages` reads the page state and its reading; the
read stage and the review write through `change.pages`. The reading blob is
content-addressed; the rows derive from it, so the page and the reading cannot
disagree.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from document.stages import PageStatus
from loft.live.content import ContentStore
from loft.live.errors import Conflict, NotFound, StaleVersion
from loft.live.page_row import (
    AdjustmentState,
    PageBundle,
    PageProjection,
    PageRow,
    PageState,
    ReadingState,
    reading_rows,
)
from loft.live.person_row import RowPosition
from loft.live.repository import Repository
from pipeline.rows_reading import RowsReading

if TYPE_CHECKING:
    from loft.live.change import Change


# TECHSPEC/08 §19.6: a repository is one collection — the reads through the
# store and the writes through the change. Splitting the page's read and write
# paths would make every caller choose a half.
# lucidlint: ignore latent-class TECHSPEC §19.6 one repository per entity family
class Pages(Repository[PageState]):
    """The page collection: read through the store, write through a change."""

    PROJECTION = PageProjection
    KIND = "page"

    def __init__(self, connection: sqlite3.Connection, content: ContentStore, change: Change | None = None) -> None:
        self.content_store: ContentStore = content
        super().__init__(connection, change)

    # -- reads -------------------------------------------------------------

    def reading(self, page_id: str) -> ReadingState | None:
        return self.projection.reading(page_id)

    def rows(self, page_id: str) -> tuple[PageRow, ...]:
        return self.projection.rows(page_id)

    def adjustment(self, page_id: str) -> AdjustmentState | None:
        return self.projection.adjustment(page_id)

    def reading_blob(self, page_id: str) -> RowsReading | None:
        reading = self.reading(page_id)
        if reading is None:
            return None
        return RowsReading.from_dict(json.loads(self.content_store.get(reading.reading_sha)))

    # -- writes ------------------------------------------------------------

    # lucidlint: ignore feature-envy the save is the page transaction's step (the change is its write seam)
    def save(
        self,
        page: PageState,
        *,
        base: int | None = None,
        reading: RowsReading | None = None,
        adjustment: bytes | None = None,
        adjustment_at: str = "",
    ) -> PageState:
        """Write a page and its reading; the rows derive from the reading blob."""
        change = self.change
        if change is None:
            raise Conflict("pages.save needs a change")
        current = self.get(page.page_id)
        if base is None:
            if current is not None:
                raise Conflict(f"page {page.page_id} exists")
            event_type = "created"
            version = page.revision if page.revision > 0 else 1
        else:
            if current is None:
                raise NotFound(f"no page {page.page_id}")
            if current.revision != base:
                raise StaleVersion(current=current, base=base)
            event_type = "superseded"
            version = base + 1
        reading_state: ReadingState | None = None
        rows: tuple[PageRow, ...] = ()
        if reading is not None:
            blob = reading.for_page(page.page_id, rotation=page.rotation, revision=version)
            sha = change.content.put(_bytes(blob.to_dict()), mime="application/json")
            rows = reading_rows(page.page_id, blob, revision=version, corrected=bool(blob.corrected))
            reading_state = ReadingState(
                page_id=page.page_id,
                reading_sha=sha,
                corrected_sha=blob.corrected,
                rows=len(rows),
                words=len(blob.words),
            )
        adjustment_state: AdjustmentState | None = None
        if adjustment is not None:
            adjustment_state = AdjustmentState(
                page_id=page.page_id,
                sha256=change.content.put(adjustment, mime="application/json"),
                updated_at=adjustment_at,
            )
        payload = page_payload(replace(page, revision=version), reading_state, adjustment_state)
        event = change.append(
            entity_kind="page",
            entity_id=page.page_id,
            event_type=event_type,
            entity_version=version,
            payload=payload,
        )
        saved = replace(page, revision=version, event_seq=event["seq"])
        self.projection.write(
            PageBundle(page=saved, reading=reading_state, rows=rows, adjustment=adjustment_state),
            RowPosition(
                version=version,
                event_no=event["event_no"],
                event_seq=event["seq"],
                updated_at=event["recorded_at"],
            ),
            base=base,
        )
        return saved

    def has_stage_state(self, page_id: str) -> bool:
        """Whether a stage has written anything for the page: its category,
        rotation, reading or correction. A page with none is already at its
        image, and a restart has nothing to clear."""
        page = self.require(page_id)
        return (
            bool(page.category)
            or page.rotation != 0
            or self.reading(page_id) is not None
            or self.adjustment(page_id) is not None
        )

    def restart_stages(self, page_id: str) -> PageState:
        """Restart the page's stages from its image — one change.

        The image and identity stay; its category, rotation, reading, rows and
        correction go, because the new bytes void everything a stage derived
        from the old ones. A page already at its image is returned untouched,
        so a repeated restart writes nothing. The status returns to `new` — it
        is a projection of those rows, not a record of its own. The reviewer's
        confirmed document is separate (its text is the document's and the
        item's), and `StageWrites.restart` keeps it. The event carries the
        restart, so a rebuild clears exactly the same rows."""
        change = self.change
        if change is None:
            raise Conflict("pages.restart_stages needs a change")
        current = self.require(page_id)
        if not self.has_stage_state(page_id):
            return current
        version = current.revision + 1
        page = replace(current, revision=version, rotation=0, category="", status=PageStatus.NEW.value)
        event = change.append(
            entity_kind="page",
            entity_id=page_id,
            event_type="superseded",
            entity_version=version,
            payload=page_payload(page, None, None, restart=True),
        )
        saved = replace(page, revision=version, event_seq=event["seq"])
        self.projection.write(
            PageBundle(page=saved, reading=None, rows=(), adjustment=None, restart=True),
            RowPosition(
                version=version,
                event_no=event["event_no"],
                event_seq=event["seq"],
                updated_at=event["recorded_at"],
            ),
            base=current.revision,
        )
        return saved

    def correct(self, page_id: str, adjustments: bytes, *, adjustment_at: str) -> PageState:
        """Record the reviewer's drawn lines as the page's current correction —
        one change. The revision advances; the reading and its rows are not
        rewritten, because the corrected rows derive from the reading plus this
        blob (a re-read's newer rows are never replaced by an older correction)."""
        change = self.change
        if change is None:
            raise Conflict("pages.correct needs a change")
        current = self.require(page_id)
        adjustment = AdjustmentState(
            page_id=page_id,
            sha256=change.content.put(adjustments, mime="application/json"),
            updated_at=adjustment_at,
        )
        version = current.revision + 1
        payload = page_payload(replace(current, revision=version), self.reading(page_id), adjustment)
        event = change.append(
            entity_kind="page",
            entity_id=page_id,
            event_type="superseded",
            entity_version=version,
            payload=payload,
        )
        saved = replace(current, revision=version, event_seq=event["seq"])
        self.projection.write_correction(
            saved,
            adjustment,
            RowPosition(
                version=version,
                event_no=event["event_no"],
                event_seq=event["seq"],
                updated_at=event["recorded_at"],
            ),
            base=current.revision,
        )
        return saved


# lucidlint: ignore record-shape the page event's _bytes wire
def _bytes(value: dict[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


@dataclass(frozen=True)
class PagePayload:
    """The page event's payload: the page, its reading and its correction.

    ``restart`` marks a stage restart: the payload carries no reading, and
    replaying it clears the page's reading, rows and correction."""

    page: PageState
    reading: ReadingState | None
    adjustment: AdjustmentState | None
    restart: bool = False

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> PagePayload:
        """The page, reading, correction and restart an event carries."""
        page = raw["page"]
        reading_raw = raw.get("reading")
        adjustment_raw = raw.get("adjustment")
        return cls(
            page=PageState(
                page_id=str(page["page_id"]),
                image_asset_id=str(page["image_asset_id"]),
                sha256=str(page["sha256"]),
                revision=0,
                rotation=int(page.get("rotation") or 0),
                category=str(page.get("category") or ""),
                status=str(page["status"]),
            ),
            reading=(
                ReadingState(
                    page_id=str(page["page_id"]),
                    reading_sha=str(reading_raw["sha256"]),
                    corrected_sha=str(reading_raw.get("corrected") or ""),
                    rows=int(reading_raw["rows"]),
                    words=int(reading_raw["words"]),
                )
                if reading_raw
                else None
            ),
            adjustment=(
                AdjustmentState(
                    page_id=str(page["page_id"]),
                    sha256=str(adjustment_raw["sha256"]),
                    updated_at=str(adjustment_raw.get("updated_at") or ""),
                )
                if adjustment_raw
                else None
            ),
            restart=bool(raw.get("restart", False)),
        )

    def bundle(self, content: ContentStore, version: int) -> PageBundle:
        """The projection's bundle at this version; the rows are re-derived
        from the reading blob (the one source)."""
        page = replace(self.page, revision=version)
        rows: tuple[PageRow, ...] = ()
        if self.reading is not None:
            blob = RowsReading.from_dict(json.loads(content.get(self.reading.reading_sha)))
            rows = reading_rows(
                page.page_id,
                blob,
                revision=version,
                corrected=bool(self.reading.corrected_sha),
            )
        return PageBundle(page=page, reading=self.reading, rows=rows, adjustment=self.adjustment, restart=self.restart)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "page": self.page.to_dict(),
            "reading": self.reading.to_dict() if self.reading is not None else None,
            "adjustment": self.adjustment.to_dict() if self.adjustment is not None else None,
        }
        if self.restart:
            payload["restart"] = True
        return payload


def page_payload(
    page: PageState,
    reading: ReadingState | None,
    adjustment: AdjustmentState | None,
    *,
    restart: bool = False,
) -> str:
    """The event payload: the page's state, its reading, its correction, and
    whether the event restarts the page's stages."""
    return json.dumps(
        PagePayload(page, reading, adjustment, restart=restart).to_dict(),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
