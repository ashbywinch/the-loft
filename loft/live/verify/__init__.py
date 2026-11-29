"""The A7 verification gate — TECHSPEC/11 §Verification.

The gate checks counts, item versions, content bytes, the identity/review/
pipeline records, a 10 items / 5 people / 5 documents sample read, rebuild
equality (the projections before and after replaying the event log), the old
tree's byte-identity, and that the dry-run's operation list is the executed
one. It never writes; the only write is the rebuild's own projection replay."""

from __future__ import annotations

from loft.live.verify.identity_sources import IdentitySources
from loft.live.verify.projections import Projections
from loft.live.verify.tree_digest import tree_digest
from loft.live.verify.verification import Verification
from loft.live.verify.verification_report import VerificationReport

__all__ = ["IdentitySources", "VerificationReport", "Projections", "tree_digest", "Verification"]
