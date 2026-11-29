"""word_ids."""

from __future__ import annotations

from typing import Any

from pipeline.evals.spike_vlm_contract.contract_error import ContractError


def word_ids(segment_id: str, raw_ids: Any, universe: int) -> tuple[int, ...]:
    """The word ids a segment read, or a refusal naming what is wrong with
    them: not a list of ints, one outside the render, one twice."""
    if not isinstance(raw_ids, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in raw_ids):
        raise ContractError(f"{segment_id}: word_ids must be a list of ints, got {raw_ids!r}")
    if not all(1 <= v <= universe for v in raw_ids):
        raise ContractError(f"{segment_id}: a word id outside 1..{universe}")
    if len(raw_ids) != len(set(raw_ids)):
        raise ContractError(f"{segment_id}: duplicate word ids {raw_ids!r}")
    return tuple(raw_ids)
