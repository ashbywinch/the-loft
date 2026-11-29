"""The constants shared by this package's records."""

from __future__ import annotations

from pipeline.evals.spike_vlm_contract.prompts import Prompts

SYSTEM_PROMPT = "\n".join(Prompts.LINES)
