"""The page commands: ticks, rotation, row texts and the drawn-lines correction."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from document.row_adjustments import RowAdjustments
from loft.live.command_apply.command_request import CommandRequest
from loft.live.command_apply.reading_rotation import rotate_reading
from loft.live.errors import Conflict, StaleVersion
from loft.live.page_row import PageState, RowCheck
from pipeline.rows_reading import RowsReading

ROTATIONS = frozenset({0, 90, 180, 270})


class PageCommands:
    """Apply one page command inside its change."""

    def __init__(self, change: Any, request: CommandRequest) -> None:
        self.change: Any = change
        self.request: CommandRequest = request

    def run(self) -> None:
        if self.request.kind == "page.ticks":
            self.ticks()
        elif self.request.kind == "page.rotation":
            self.rotation()
        elif self.request.kind == "page.row_texts":
            self.row_texts()
        elif self.request.kind == "page.correction":
            self.correction()
        else:
            raise ValueError(f"unknown page command kind: {self.request.kind!r}")

    def _guard(self, page: PageState) -> int:
        """The base revision the event will advance from; a moved page is stale."""
        base = page.revision if self.request.base_version is None else self.request.base_version
        if page.revision != base:
            raise StaleVersion(current=page, base=base)
        return base

    def ticks(self) -> None:
        ticks = self._parse_ticks()
        page = self.change.pages.require(self.request.target_id)
        base = self._guard(page)
        actor = self.request.actor
        at = datetime.now(UTC).isoformat()
        others = tuple(check for check in self.change.pages.checks(page.page_id) if check.reviewer_person_id != actor)
        mine = tuple(
            RowCheck(
                page_id=page.page_id,
                ordinal=ordinal,
                reviewer_person_id=actor,
                state=state,
                at=at,
            )
            for ordinal, state in ticks
        )
        self.change.pages.set_checks(page.page_id, others + mine, base=base)

    def _parse_ticks(self) -> tuple[tuple[int, str], ...]:
        raw = self.request.payload.get("ticks")
        if not isinstance(raw, list):
            raise ValueError("page.ticks needs a ticks list")
        ticks: list[tuple[int, str]] = []
        for entry in raw:
            if not isinstance(entry, dict):
                raise ValueError(f"a tick must be an object: {entry!r}")
            ordinal = entry.get("ordinal")
            if isinstance(ordinal, bool) or not isinstance(ordinal, int) or ordinal < 1:
                raise ValueError(f"a tick needs a row ordinal >= 1: {ordinal!r}")
            checked = entry.get("checked")
            if not isinstance(checked, bool):
                raise ValueError(f"a tick must say whether it is checked: {entry!r}")
            ticks.append((ordinal, "checked" if checked else "unchecked"))
        return tuple(ticks)

    def rotation(self) -> None:
        rotation = self.request.payload.get("rotation")
        if isinstance(rotation, bool) or not isinstance(rotation, int) or rotation not in ROTATIONS:
            raise ValueError(f"rotation must be one of 0, 90, 180 or 270: {rotation!r}")
        page = self.change.pages.require(self.request.target_id)
        if page.rotation == rotation:
            return
        base = self._guard(page)
        reading = self.change.pages.reading_blob(page.page_id)
        if reading is None:
            self.change.pages.save(replace(page, rotation=rotation), base=base)
            return
        steps = ((rotation - page.rotation) % 360) // 90
        rotated = rotate_reading(reading, steps)
        self.change.pages.save(replace(page, rotation=rotation), reading=rotated, base=base)

    def row_texts(self) -> None:
        texts = self._parse_texts()
        page = self.change.pages.require(self.request.target_id)
        base = self._guard(page)
        reading = self.change.pages.reading_blob(page.page_id)
        if reading is None:
            raise Conflict(f"page {page.page_id} has no reading to edit")
        updated = RowsReading.from_dict(reading.to_dict())
        updated.lines = [dict(line) for line in updated.lines]
        for ordinal, text in texts.items():
            if ordinal < 1 or ordinal > len(updated.lines):
                raise ValueError(f"no row ordinal {ordinal} on page {page.page_id}")
            updated.lines[ordinal - 1]["text"] = text
        self.change.pages.save(page, reading=updated, base=base)

    def _parse_texts(self) -> dict[int, str]:
        raw = self.request.payload.get("texts")
        if not isinstance(raw, dict):
            raise ValueError("page.row_texts needs a texts object")
        texts: dict[int, str] = {}
        for key, value in raw.items():
            if isinstance(key, bool):
                raise ValueError(f"row text key must be an ordinal: {key!r}")
            try:
                ordinal = int(key)
            except (TypeError, ValueError) as error:
                raise ValueError(f"row text key must be an ordinal: {key!r}") from error
            if not isinstance(value, str):
                raise ValueError(f"row text for ordinal {key!r} must be a string")
            texts[ordinal] = value
        return texts

    def correction(self) -> None:
        lines = self.request.payload.get("lines")
        if not isinstance(lines, list):
            raise ValueError("page.correction needs a lines list")
        adjustments = RowAdjustments.from_dict({"lines": lines})
        blob = (json.dumps(adjustments.to_dict(), ensure_ascii=False, indent=1) + "\n").encode("utf-8")
        page = self.change.pages.require(self.request.target_id)
        base = self._guard(page)
        self.change.pages.correct(
            page.page_id,
            blob,
            adjustment_at=datetime.now(UTC).isoformat(),
            base=base,
        )
