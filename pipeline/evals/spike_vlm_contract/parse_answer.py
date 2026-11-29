"""parse_answer."""

from __future__ import annotations

import json
from typing import Any

from pipeline.evals.spike_vlm_contract.contract_error import ContractError
from pipeline.evals.spike_vlm_contract.segment import Segment


def parse_answer(answer: str, universe: int) -> list[Segment]:
    """The contract's reader: the model's answer as its segments, every one
    judged against the render universe (see ``Segment``). An answer with no
    segments, and an id claimed twice, fail loudly here.

    This module reads its own answer because the wire is the render's WORD-id
    contract; document.transcript's parser speaks the product's ROW contract.
    """
    raw_segments = _segments_of(answer)
    if not raw_segments:
        raise ContractError("no segments in the answer")
    segments: list[Segment] = []
    claimed: set[str] = set()
    for raw in raw_segments:
        segment = Segment.from_dict(raw, universe)
        if segment.id in claimed:
            raise ContractError(f"duplicate segment id: {segment.id!r}")
        claimed.add(segment.id)
        segments.append(segment)
    return segments


def _segments_of(answer: str) -> list[Any]:
    """The answer's raw segments, or a refusal: the model sometimes wraps its
    JSON in a markdown fence, and the envelope must be
    ``{"segments": [...]}``."""
    fence = "```"  # the markdown fence the model sometimes wraps its JSON in
    stripped = answer.strip()
    if stripped.startswith(fence):
        lines = stripped.splitlines()
        lines = lines[1:] if lines[0].strip().startswith(fence) else lines
        stripped = "\n".join(line for line in lines if not line.strip().startswith(fence)).strip()
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise ContractError(f"the answer is not JSON: {answer[:200]!r}") from exc
    if not isinstance(parsed, dict) or not isinstance(parsed.get("segments"), list):
        raise ContractError(f"the answer has no segments list: {answer[:200]!r}")
    return parsed["segments"]
