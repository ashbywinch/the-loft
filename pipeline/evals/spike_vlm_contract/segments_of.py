"""segments_of."""

from __future__ import annotations

import json
from typing import Any

from pipeline.evals.spike_vlm_contract.contract_error import ContractError


def segments_of(answer: str) -> list[Any]:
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
