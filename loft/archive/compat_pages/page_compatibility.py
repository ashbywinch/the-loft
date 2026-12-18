"""PageCompatibility."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from loft.archive.compat_pages.adjusted_rows import adjusted_rows
from loft.archive.compat_pages.direct_receipt import DirectReceipt
from loft.document.rows.rows import Rows
from loft.document.words import Words
from loft.live.atomic import atomic_write
from loft.live.protocols import PageStore
from loft.pipeline.sync import BatchReadings, JobState, PageJobState
from loft.records.page_text import text_of_lines


def _recorded_at(stamp: str) -> float:
    """A job's `updated_at` as epoch seconds; now when it is unreadable.

    Every writer stamps `datetime.now(UTC).isoformat()`, so a stamp without
    an offset is a corrupt record, not a local time: it is unreadable, and
    takes the fallback. Guessing a zone would place it wrong AND hide the
    writer that produced it."""
    try:
        parsed = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return time.time()
    if parsed.tzinfo is None:
        return time.time()
    return parsed.timestamp()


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
        (always written, so a page that produced none still has the empty file
        the old writer left) and the page text. The readers that parse the work
        files see what the old writer left."""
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
        left = readings.words_path(page_name)
        atomic_write(left, json.dumps(Words(list(reading.words)).to_dict(), ensure_ascii=False, indent=1) + "\n")
        written.append(str(left))
        text_path = readings.artefacts.text(page_name)
        atomic_write(text_path, text_of_lines(reading.lines) + "\n")
        written.append(str(text_path))
        return tuple(written)

    def write_direct(self, page_id: str, kind: str) -> tuple[str, ...]:
        """Write a direct read's text and completion marker from the rows.

        A direct read (printed prose or a form) has one row per line of text and
        no geometry. The text is the rows' own, blank lines kept — a printed
        letter's paragraph breaks are content. The marker is the stage's receipt
        for the readers that check its existence."""
        page = self.store.pages.get(page_id)
        reading = self.store.pages.reading_blob(page_id)
        if page is None or reading is None:
            return ()
        batch_id, page_name = page_id.split("/", 1)
        artefacts = BatchReadings(self.work_dir, batch_id).artefacts
        text = "\n".join(str(line.get("text", "")) for line in reading.lines)
        text_path = artefacts.text(page_name)
        atomic_write(text_path, text + "\n")
        marker = artefacts.marker(page_name, kind)
        atomic_write(marker, json.dumps(DirectReceipt(page_name, len(text)).to_dict(), ensure_ascii=False) + "\n")
        return (str(text_path), str(marker))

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
        the states the review surface polls ("transcribing"/"failed"), each
        with the moment it was recorded. The payload ignores a state older
        than the page's text: a state cannot outlive the reading it speaks
        about (sync.page_job_state)."""
        state: dict[str, dict[str, object]] = {}
        for job in self.store.jobs.latest_for_batch(batch_id):
            page_name = job.entity_id.split("/", 1)[1] if "/" in job.entity_id else job.entity_id
            at = _recorded_at(job.updated_at)
            if job.status in ("pending", "running"):
                state[page_name] = PageJobState(JobState.TRANSCRIBING, at).to_dict()
            elif job.status == "failed":
                state[page_name] = PageJobState(JobState.FAILED, at).to_dict()
        jobs_path = BatchReadings(self.work_dir, batch_id).guess_dir / ".jobs.json"
        if not state:
            jobs_path.unlink(missing_ok=True)
            return ()
        atomic_write(jobs_path, json.dumps(state, indent=1) + "\n")
        return (str(jobs_path),)
