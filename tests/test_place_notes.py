"""The place-note eval — a place's note is what the reader sees as the
place's description; it must never carry the machine's process status
("verification pending (Rule O)", "TODO", …). The import flow tracks
verification in the data (coordinate precision, the stage-3 review), never
in the note text.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from loft.archive.archive import Archive
from loft.live.file_store import DiskStore
from loft.records.loft_paths import LoftPaths

REPO = Path(__file__).resolve().parents[1]

# process jargon that must never reach a reader-facing description
JARGON = re.compile(
    r"pending|\(rule|verification|unverified|todo|tbd|needs review|review required",
    re.IGNORECASE,
)


@pytest.mark.archive
@pytest.mark.skipif(not (LoftPaths.ARCHIVE_DIR / "people.json").exists(), reason="archive not bootstrapped yet")
def test_place_notes_never_carry_process_status() -> None:
    archive = Archive(DiskStore(LoftPaths.ARCHIVE_DIR))
    table = archive.get_identity("places")
    if table is None:
        return  # a fresh archive predating the places seam has no notes to check
    offenders = []
    for place in table.places:
        note = place.note
        if JARGON.search(note):
            offenders.append((place.id, note))
    assert not offenders, f"place notes carry process jargon: {offenders}"
