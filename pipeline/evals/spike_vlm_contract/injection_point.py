"""injection_point."""

from __future__ import annotations

from typing import Any

from pipeline.evals.spike_vlm_contract.contract_error import ContractError


def injection_point(segment_id: str, kind: str, raw_point: Any, universe: int) -> int | None:
    """The injection's required point (the word id the injection lands after),
    or None for non-injections — which FORBID the field outright."""
    if kind == "injection":
        if not isinstance(raw_point, dict):
            raise ContractError(f"{segment_id}: an injection REQUIRES injection_point")
        candidate = raw_point.get("after")
        if not isinstance(candidate, int) or isinstance(candidate, bool) or not 1 <= candidate <= universe:
            raise ContractError(
                f"{segment_id}: injection_point.after must be a word id in 1..{universe}, got {candidate!r}"
            )
        return candidate
    if raw_point is not None:
        raise ContractError(f"{segment_id}: only an injection may carry injection_point ({raw_point!r})")
    return None
