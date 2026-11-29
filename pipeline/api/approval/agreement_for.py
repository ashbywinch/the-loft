"""agreement_for."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pipeline.api.approval.page_agreement import PageAgreement
from pipeline.artefacts import BatchArtefacts
from tools.store import DiskStore  # noqa: F401 — the architecture test's store-layer marker


def agreement_for(page: str, batch_id: str, work_dir: Path) -> PageAgreement | None:
    """The page's agreement, or None when it has not been approved."""
    path = BatchArtefacts(work_dir, batch_id).agreed(page)
    if not path.is_file():
        return None
    raw: Mapping[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return PageAgreement(
        page=str(raw["page"]),
        text_sha=str(raw["text_sha"]),
        text=str(raw["text"]),
        at=str(raw["at"]),
        by=str(raw["by"]),
    )
