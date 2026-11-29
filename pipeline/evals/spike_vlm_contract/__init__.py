"""Schema v1 of the VLM word-segmentation spike (milestone 3,
docs/PLAN/geometry-experiments-log.md).

The JSON contract: the VLM returns {"segments": [{id, type, transcript?,
word_ids, injection_point?}]} over the numbered render. This module validates
it deterministically — a garbage response is a loud failure, never a silent
merge (the plan's reconciliation), and it builds the prompt from the segment
definition the user pointed to (L3: a segment is a logically consecutive
run of writing).

Pure: no model call, no network, no image — the numbered render is the
caller's; here live the words of the contract, and the `Segment` record that
owns this wire."""

from __future__ import annotations

from pipeline.evals.spike_vlm_contract.constants import SYSTEM_PROMPT
from pipeline.evals.spike_vlm_contract.contract_error import ContractError
from pipeline.evals.spike_vlm_contract.injection_point import injection_point
from pipeline.evals.spike_vlm_contract.parse_answer import parse_answer
from pipeline.evals.spike_vlm_contract.prompts import Prompts
from pipeline.evals.spike_vlm_contract.reconcile import reconcile
from pipeline.evals.spike_vlm_contract.reconciliation import Reconciliation
from pipeline.evals.spike_vlm_contract.segment import Segment
from pipeline.evals.spike_vlm_contract.segments_of import segments_of
from pipeline.evals.spike_vlm_contract.transcript import transcript
from pipeline.evals.spike_vlm_contract.user_prompt import user_prompt
from pipeline.evals.spike_vlm_contract.word_ids import word_ids

__all__ = [
    "ContractError",
    "injection_point",
    "parse_answer",
    "Prompts",
    "reconcile",
    "Reconciliation",
    "Segment",
    "segments_of",
    "transcript",
    "user_prompt",
    "word_ids",
    "SYSTEM_PROMPT",
]
