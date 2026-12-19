"""Recover the review state of batches whose work tree outlived their registry rows.

A work directory is the durable machine-stage output; a registry record is the
batch's adoption row. A batch whose work directory exists with a valid batch id
but whose registry record is gone is invisible to the hub even though the
pages, rows and boundaries are still on disk. This repair reconstructs the
record from the work files and the scan folder they came from, writes it back,
and imports the batch through the same pipeline importer the migration uses,
so the database and the hub see the work again. Nothing is edited by hand and
every run requires the verified backup marker.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageOps

from loft.archive.import_claims import import_claims
from loft.archive.import_pipeline import PipelineReport, import_pipeline
from loft.live.backup import check_marker
from loft.live.pipeline_store import PipelineStore
from loft.live.registry import list_batches, record_path
from loft.live.store import LiveStore
from loft.pipeline.adopt import is_page_image
from loft.pipeline.artefacts import BatchArtefacts
from loft.records.batch_record import BatchRecord
from loft.records.boundary import Boundary
from loft.records.loft_paths import LoftPaths

_ORPHAN_ID = re.compile(r"^adopt-(\d{8}-\d{6}-\d{6})$")


class RepairError(RuntimeError):
    """A work directory could not be matched unambiguously to its scan folder."""


@dataclass(frozen=True)
class RecoveredBatch:
    """One orphan work directory and the registry record reconstructed for it."""

    batch_id: str
    record: BatchRecord
    source: Path


@dataclass(frozen=True)
class RepairReport:
    """What the repair found, wrote and imported."""

    recovered: tuple[RecoveredBatch, ...]
    imported: PipelineReport | None
    claims_opened: tuple[str, ...] = ()
    dry_run: bool = False


class _Orphan:
    """One adopt work directory, reading its own artefacts and scan folder."""

    def __init__(self, batch_id: str, work_dir: Path, scan_area: Path) -> None:
        self.batch_id: str = batch_id
        self.artefacts: BatchArtefacts = BatchArtefacts(work_dir, batch_id)
        self.scan_area: Path = scan_area

    def recovered(self) -> RecoveredBatch | None:
        pages = self.pages()
        if not pages:
            return None
        source = self.source(pages)
        pages_hash = {page: hashlib.sha256((source / page).read_bytes()).hexdigest() for page in sorted(pages)}
        boundaries = self.boundaries()
        record = BatchRecord(
            batch_id=self.batch_id,
            path=source,
            label="",
            source="external",
            status=BatchRecord.STATUS_REVIEW if boundaries is not None else BatchRecord.STATUS_PENDING,
            arrived_at=_arrived_at(self.batch_id.removeprefix("adopt-")),
            started_at="",
            started_pid=0,
            started_host="",
            pages=pages_hash,
            fingerprint=sorted(pages_hash.values()),
            boundaries=boundaries,
            content_changed=False,
        )
        return RecoveredBatch(self.batch_id, record, source)

    def pages(self) -> tuple[str, ...]:
        classify = self.artefacts.classify
        if not classify.is_file():
            return ()
        try:
            entries = json.loads(classify.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RepairError(f"{classify} is unreadable: {error}") from error
        if not isinstance(entries, dict):
            raise RepairError(f"{classify} is not a page classification map")
        return tuple(sorted(str(page) for page in entries))

    def source(self, pages: tuple[str, ...]) -> Path:
        if not self.scan_area.is_dir():
            raise RepairError(f"{self.batch_id}: the scan area {self.scan_area} does not exist")
        candidates: list[Path] = []
        for candidate in sorted(path for path in self.scan_area.rglob("*") if path.is_dir()):
            names = tuple(
                sorted(str(path.relative_to(candidate)) for path in candidate.rglob("*") if is_page_image(path))
            )
            if names == pages:
                candidates.append(candidate)
        if len(candidates) > 1:
            candidates = [candidate for candidate in candidates if self.dimensions_match(candidate, pages)]
        if not candidates:
            raise RepairError(f"{self.batch_id}: no scan folder holds the pages {list(pages)}")
        if len(candidates) > 1:
            raise RepairError(
                f"{self.batch_id}: ambiguous scan folder for {list(pages)}: {[str(path) for path in candidates]}"
            )
        return candidates[0]

    def dimensions_match(self, source: Path, pages: tuple[str, ...]) -> bool:
        for page in pages:
            oriented = self.artefacts.oriented(page)
            if not oriented.is_file():
                continue
            try:
                with Image.open(oriented) as turned, Image.open(source / page) as original:
                    if ImageOps.exif_transpose(original).size != turned.size:
                        return False
            except OSError:
                return False
        return True

    def boundaries(self) -> list[Boundary] | None:
        path = self.artefacts.boundaries
        if not path.is_file():
            return None
        try:
            raw: Any = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RepairError(f"{path} is unreadable: {error}") from error
        if not isinstance(raw, list):
            raise RepairError(f"{path} is not a boundary list")
        return [Boundary.from_dict(entry) for entry in raw]


def orphan_work_batches(
    registry_dir: Path,
    work_dir: Path,
    scan_area: Path,
) -> tuple[RecoveredBatch, ...]:
    """Every adopt work directory missing from the registry, reconstructed."""
    registered = {record.batch_id for record in list_batches(registry_dir)} if registry_dir.is_dir() else set()
    recovered: list[RecoveredBatch] = []
    if not work_dir.is_dir():
        return ()
    for folder in sorted(work_dir.iterdir()):
        if not folder.is_dir() or folder.name in registered:
            continue
        if _ORPHAN_ID.match(folder.name) is None:
            continue
        item = _Orphan(folder.name, work_dir, scan_area).recovered()
        if item is not None:
            recovered.append(item)
    return tuple(recovered)


def repair_review(
    store: LiveStore,
    *,
    workspace: Path,
    scan_area: Path,
    backup_marker: Path,
    dry_run: bool = False,
) -> RepairReport:
    """Recover orphan work directories and import their review state."""
    check_marker(backup_marker)
    registry_dir = workspace / LoftPaths.REGISTRY
    work_dir = workspace / LoftPaths.WORK
    recovered = orphan_work_batches(registry_dir, work_dir, scan_area)
    if dry_run or not recovered:
        return RepairReport(recovered, None, (), dry_run)
    writer = PipelineStore(registry_dir)
    for item in recovered:
        text = json.dumps(item.record.to_dict(), indent=1, ensure_ascii=False) + "\n"
        writer.write(record_path(item.batch_id, registry_dir).name, text)
    imported = import_pipeline(store, workspace, backup_marker=backup_marker)
    claims = import_claims(store)
    return RepairReport(recovered, imported, claims.opened)


def _arrived_at(stamp: str) -> str:
    moment = datetime.strptime(stamp, "%Y%m%d-%H%M%S-%f").replace(tzinfo=UTC)
    return moment.isoformat(timespec="seconds")
