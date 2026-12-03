"""PageCompatibility."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

from document.words import Words
from loft.live.compat_pages.adjusted_rows import adjusted_rows
from loft.live.protocols import PageStore
from pipeline.api.sync import BatchReadings
from pipeline.page_text import text_of_lines
from pipeline.rows.rows import Rows
from tools.atomic import atomic_write


class PageCompatibility:
    """Write one page's correction and rotation into the old work tree."""

    def __init__(self, store: PageStore, work_dir: Path) -> None:
        self.store: PageStore = store
        self.work_dir: Path = work_dir

    def write(self, page_id: str) -> tuple[str, ...]:
        """Write the page's drawn lines and the rows they made; return the
        paths written. An uncorrected page writes nothing."""
        page = self.store.pages.get(page_id)
        adjustment = self.store.pages.adjustment(page_id)
        reading = self.store.pages.reading_blob(page_id)
        if page is None or adjustment is None or reading is None:
            return ()
        drawn = self.store.content.get(adjustment.sha256).decode("utf-8")
        batch_id, page_name = page_id.split("/", 1)
        readings = BatchReadings(self.work_dir, batch_id)
        adjustments_path = readings.adjustments_path(page_name)
        atomic_write(adjustments_path, drawn)
        rows_path = readings.adjusted_rows_path(page_name)
        atomic_write(
            rows_path, json.dumps(Rows.to_dict(adjusted_rows(reading, drawn)), ensure_ascii=False, indent=1) + "\n"
        )
        return (str(adjustments_path), str(rows_path))

    def write_reading(self, page_id: str) -> tuple[str, ...]:
        """Write the page's reading into the old work tree: its rows, the words
        (the blob's words, in `words.json`) and the page text. The readers that
        parse the work files see what the old writer left."""
        page = self.store.pages.get(page_id)
        reading = self.store.pages.reading_blob(page_id)
        if page is None or reading is None:
            return ()
        batch_id, page_name = page_id.split("/", 1)
        readings = BatchReadings(self.work_dir, batch_id)
        rows_path = readings.rows_path(page_name)
        atomic_write(
            rows_path,
            json.dumps(replace(reading, page=page_name, words=()).to_dict(), ensure_ascii=False, indent=1) + "\n",
        )
        written = [str(rows_path)]
        if reading.words:
            words_path = readings.words_path(page_name)
            atomic_write(
                words_path, json.dumps(Words(list(reading.words)).to_dict(), ensure_ascii=False, indent=1) + "\n"
            )
            written.append(str(words_path))
        text_path = readings.artefacts.text(page_name)
        atomic_write(text_path, text_of_lines(reading.lines) + "\n")
        written.append(str(text_path))
        return tuple(written)

    def write_rotation(self, page_id: str) -> tuple[str, ...]:
        """Write the rotated reading and its words from the stored blob, and
        drop the correction files the rotation invalidated (their boxes
        describe the pre-turn frame)."""
        page = self.store.pages.get(page_id)
        reading = self.store.pages.reading_blob(page_id)
        if page is None or reading is None:
            return ()
        batch_id, page_name = page_id.split("/", 1)
        readings = BatchReadings(self.work_dir, batch_id)
        rows_path = readings.rows_path(page_name)
        atomic_write(
            rows_path,
            json.dumps(replace(reading, page=page_name, words=()).to_dict(), ensure_ascii=False, indent=1) + "\n",
        )
        written = [str(rows_path)]
        if reading.words:
            # a reading without persisted words (a pre-words read) has no
            # words file — an empty one would read as "the correction has
            # nothing to group" instead of "the words were never read"
            words_path = readings.words_path(page_name)
            atomic_write(
                words_path,
                json.dumps({"words": [word.to_dict() for word in reading.words]}, ensure_ascii=False, indent=1) + "\n",
            )
            written.append(str(words_path))
        readings.adjustments_path(page_name).unlink(missing_ok=True)
        readings.adjusted_rows_path(page_name).unlink(missing_ok=True)
        return tuple(written)

    def write_jobs(self, batch_id: str) -> tuple[str, ...]:
        """Write the batch's `.jobs.json` from the latest live job per page —
        the states the review surface polls ("transcribing"/"failed")."""
        state: dict[str, str] = {}
        for job in self.store.jobs.latest_for_batch(batch_id):
            page_name = job.entity_id.split("/", 1)[1] if "/" in job.entity_id else job.entity_id
            if job.status in ("pending", "running"):
                state[page_name] = "transcribing"
            elif job.status == "failed":
                state[page_name] = "failed"
        jobs_path = BatchReadings(self.work_dir, batch_id).guess_dir / ".jobs.json"
        if not state:
            jobs_path.unlink(missing_ok=True)
            return ()
        atomic_write(jobs_path, json.dumps(state, indent=1) + "\n")
        return (str(jobs_path),)
