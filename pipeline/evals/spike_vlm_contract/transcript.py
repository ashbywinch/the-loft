"""transcript."""

from __future__ import annotations

from typing import Any

from pipeline.evals.spike_vlm_contract.contract_error import ContractError


def transcript(segment_id: str, kind: str, raw_transcript: Any) -> str | None:
    """The segment's transcript: a rule may state none (None — the wire omits
    the key); every other type must state a non-empty one."""
    if kind == "rule":
        if raw_transcript is not None and not isinstance(raw_transcript, str):
            raise ContractError(f"{segment_id}: a rule's transcript, when present, is a string")
        return raw_transcript if isinstance(raw_transcript, str) else None
    if not isinstance(raw_transcript, str) or not raw_transcript:
        raise ContractError(f"{segment_id}: missing transcript")
    return raw_transcript
