"""The verification gates — TECHSPEC/11 §Verification and the schema's gates.

`Verification` is the A7 migration gate: counts, item versions, content bytes,
the identity/review/pipeline records, a 10 items / 5 people / 5 documents
sample read, rebuild equality (the projections before and after replaying the
event log), the old tree's byte-identity, and that the dry-run's operation list
is the executed one. It never writes; the only write is the rebuild's own
projection replay.

`Gates` is the store's own validity, `loft verify --gates`: every byte-backed
content blob hashes to its sha, and every confirmed document names a live item
(TECHSPEC/05 §18.12)."""

from __future__ import annotations

from loft.archive.verify.gates import Gates
from loft.archive.verify.identity_sources import IdentitySources
from loft.archive.verify.projections import Projections
from loft.archive.verify.tree_digest import tree_digest
from loft.archive.verify.verification import Verification
from loft.archive.verify.verification_report import VerificationReport

__all__ = ["Gates", "IdentitySources", "VerificationReport", "Projections", "tree_digest", "Verification"]
