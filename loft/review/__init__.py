"""The review's claims — the unit of work in the document-ingest review.

A claim is an assertion the document or the conversation makes that might
need to be recorded, its evidence, and the phases it resolves through
(identity → disposition → population → closed). The conversation is the
queue (`ClaimQueue`), worked depth-first; the transcript stays
`Session`/`Attempt`/`Message` in `loft/records/records.py`.

Design: `docs/PLAN/INGEST-PLAN.md`; requirements: `docs/PRD/INGEST-PRD.md`.
"""

from __future__ import annotations

from loft.review.assertion import Assertion
from loft.review.claim import Claim, ClaimPhase
from loft.review.claim_questions import ClaimQuestions
from loft.review.detail import Detail
from loft.review.disposition import Disposition
from loft.review.entity_ref import EntityRef
from loft.review.evidence import Evidence
from loft.review.identification import Identification
from loft.review.queue import ClaimQueue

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
