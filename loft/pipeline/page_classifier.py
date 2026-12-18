"""The page classifier: the vision model's one small call per raw page.

The classifier is the process, not the vocabulary: it owns the prompt, the
call budget and the injected HTTP seam. The category vocabulary and the
routing rule live on `PageClassification`, the record they describe.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from loft.pipeline.model.vlm import VlmError, extract_json, transcribe_image_vlm
from loft.records.page_classification import PageClassification


@dataclass(frozen=True)
class PageClassifier:
    """One classifier: the prompt, the call budget and the HTTP seam."""

    PROMPT: ClassVar[str] = (
        "What does this scanned page SHOW? Reply with JSON only: "
        '{"kind": "photograph"|"printed"|"handwriting"|"postcard_face"|"form"|"drawing"}. '
        '"photograph": a picture of people, places or things — a snapshot, however it was scanned; '
        '"printed": writing made by type, print or typescript — a typed letter, a newspaper, a caption; '
        '"handwriting": writing made by hand — pen or pencil, however neat; '
        '"postcard_face": the PICTURE side of a postcard — a photograph or illustration. '
        'Its reverse (the message and the address) is "handwriting", never "postcard_face"; '
        '"form": a form — printed labels and the entries filled against them; '
        '"drawing": an illustration or sketch, not a photograph. '
        'Judge the page\'s content, never its paper: a scanned printed letter is "printed" '
        "even though the scan is photographic."
    )

    max_tokens: int = 1000
    timeout: float = 120.0
    api_key: str | None = None
    urlopen: Any = None

    def classify(self, image: Path) -> PageClassification:
        """The page's content category, named by the vision model that reads the
        image itself — one small call per raw page, thinking off, so the answer
        is a reading and not a deliberation."""
        answer = transcribe_image_vlm(
            image,
            system="You classify scanned pages.",
            user_text=PageClassifier.PROMPT,
            max_tokens=self.max_tokens,
            timeout=self.timeout,
            api_key=self.api_key,
            urlopen=self.urlopen,
        )
        raw = extract_json(answer.answer)
        if not isinstance(raw, dict):
            raise VlmError(f"no classification in the model's answer: {answer.answer[:120]!r}")
        try:
            kind = str(raw["kind"]).strip().lower()
        except (KeyError, TypeError) as e:
            raise VlmError(f"unusable classification: {answer.answer[:120]!r}") from e
        if kind not in PageClassification.CONTENT_KINDS:
            raise VlmError(f"unusable classification: {answer.answer[:120]!r}")
        return PageClassification(kind)
