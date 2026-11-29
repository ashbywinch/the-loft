"""parse_answer."""

from __future__ import annotations

from pipeline.evals.spike_vlm_contract.contract_error import ContractError
from pipeline.evals.spike_vlm_contract.segment import Segment
from pipeline.evals.spike_vlm_contract.segments_of import segments_of


def parse_answer(answer: str, universe: int) -> list[Segment]:
    """The contract's reader: the model's answer as its segments, every one
    judged against the render universe (see ``Segment``). An answer with no
    segments, and an id claimed twice, fail loudly here.

    This module reads its own answer because the wire is the render's WORD-id
    contract; document.transcript's parser speaks the product's ROW contract.
    """
    raw_segments = segments_of(answer)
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
