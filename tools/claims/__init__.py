"""The review's claims — the unit of work in the document-ingest review.

A claim is an assertion the document or the conversation makes that might
need to be recorded, its evidence, and the phases it resolves through
(identity → disposition → population → closed). The conversation is the
queue (`ClaimQueue`), worked depth-first; the transcript stays
`Session`/`Attempt`/`Message` in `tools/records.py`.

Design: `docs/PLAN/INGEST-PLAN.md`; requirements: `docs/PRD/INGEST-PRD.md`.
"""

from __future__ import annotations

from tools.claims.assertion import Assertion
from tools.claims.claim import Claim, ClaimPhase
from tools.claims.claim_questions import ClaimQuestions
from tools.claims.detail import Detail
from tools.claims.disposition import Disposition
from tools.claims.entity_ref import EntityRef
from tools.claims.evidence import Evidence
from tools.claims.identification import Identification
from tools.claims.queue import ClaimQueue

__all__ = [
    "Assertion",
    "Claim",
    "ClaimPhase",
    "ClaimQuestions",
    "ClaimQueue",
    "Detail",
    "Disposition",
    "EntityRef",
    "Evidence",
    "Identification",
]
