"""The constants shared by this package's records."""

from __future__ import annotations

from loft.evals.spike_vlm_contract.prompts import Prompts

SYSTEM_PROMPT = "\n".join(Prompts.LINES)
