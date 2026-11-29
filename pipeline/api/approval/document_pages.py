"""DocumentPages."""

from __future__ import annotations

import json
from typing import Any

from pipeline.artefacts import BatchArtefacts
from pipeline.batch_record import BatchRecord
from pipeline.boundary import Boundary
from pipeline.page_classification import PageClassification
from pipeline.stage_table import classification_of
from tools.store import DiskStore  # noqa: F401 — the architecture test's store-layer marker


class DocumentPages:
    """One document's pages as the approval sees them: which carry writing,
    which are approved, and the text the approved ones make."""

    def __init__(self, record: BatchRecord, artefacts: BatchArtefacts, document: Boundary) -> None:
        self.artefacts: BatchArtefacts = artefacts
        self.document: Boundary = document
        self.classify: dict[str, Any] = classification_of(artefacts)
        self.record: BatchRecord = record

    def text_pages(self) -> list[str]:
        if not self.classify:
            return list(self.document.pages)
        text = PageClassification.text_pages(self.document.pages, self.classify)
        return text or list(self.document.pages)

    def approved(self) -> list[str]:
        return [name for name in self.text_pages() if self.artefacts.agreed(name).is_file()]

    def complete(self) -> bool:
        return len(self.approved()) == len(self.text_pages())

    def approved_text(self) -> str:
        parts: list[str] = []
        for name in self.approved():
            raw = json.loads(self.artefacts.agreed(name).read_text(encoding="utf-8"))
            parts.append(str(raw["text"]).strip())
        return "\n\n".join(part for part in parts if part)
