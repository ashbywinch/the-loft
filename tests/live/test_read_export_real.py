"""B6b's real-archive acceptance: the exported read equals the real reading.

Runs only under `make verify` (`-m archive`); CI has no archive. A real page's
reading and words are imported into a scratch database, written through the
service, and exported to a scratch work tree: the rows (the draft lines), the
words and the text must equal the real files the old writer left. The reading's
`revision` is the page's revision now (the live store's optimistic version),
not the file's own count, so the line records and the two text artefacts are
compared byte-for-byte and the version is checked against the page.
"""

# lucidlint: ignore-file fakefs the check reads the real work tree and writes a real
# SQLite database and a scratch tree — C-level I/O, the testing standard's
# real-FS exception.

from __future__ import annotations

import json
from pathlib import Path

import pytest

from loft.archive.compat_pages import PageCompatibility
from loft.live.page_row import PageState
from loft.live.page_writes import PageWrites
from loft.live.store import LiveStore
from loft.records.loft_paths import LoftPaths
from loft.records.rows_reading import RowsReading

BATCH = "adopt-20260813-201004"
PAGES = ("page-01", "page-02")
GUESS = LoftPaths.WORK_DIR / BATCH / "ocr-guess"


def _real(page: str) -> tuple[dict, dict]:
    reading = json.loads((GUESS / f"{page}.rows.json").read_text(encoding="utf-8"))
    words = json.loads((GUESS / f"{page}.words.json").read_text(encoding="utf-8"))
    return reading, words


@pytest.mark.archive
@pytest.mark.skipif(not (GUESS / "page-01.rows.json").exists(), reason="work tree not mounted")
def test_the_real_reading_exports_the_real_files(tmp_path: Path) -> None:
    store = LiveStore.create(tmp_path / "loft.db", app_version="test")
    scratch = tmp_path / "work"
    try:
        for page in PAGES:
            reading, words = _real(page)
            page_name = f"{page}.jpg"
            page_id = f"{BATCH}/{page_name}"
            with store.change(actor="import") as change:
                change.pages.save(
                    PageState(
                        page_id=page_id,
                        image_asset_id=page_id,
                        sha256=f"sha-{page}",
                        revision=1,
                        rotation=0,
                        category="handwriting",
                        status="rows_pending",
                    )
                )
            page_reading = RowsReading.from_dict({**reading, "words": words["words"]})
            PageWrites(store).read(page_id, page_reading, actor="pipeline")
            assert PageCompatibility(store, scratch).write_reading(page_id)
            exported = scratch / BATCH / "ocr-guess"
            exported_rows = json.loads((exported / f"{page}.rows.json").read_text(encoding="utf-8"))
            assert exported_rows["lines"] == reading["lines"], f"{page}: the draft rows differ from the real reading"
            assert exported_rows["revision"] == store.pages.require(page_id).revision, (
                f"{page}: the reading's revision is the page's version"
            )
            assert (exported / f"{page}.words.json").read_bytes() == (GUESS / f"{page}.words.json").read_bytes(), (
                f"{page}: the words differ from the real file"
            )
            assert (exported / f"{page}.txt").read_bytes() == (GUESS / f"{page}.txt").read_bytes(), (
                f"{page}: the text differs from the real file"
            )
    finally:
        store.close()
