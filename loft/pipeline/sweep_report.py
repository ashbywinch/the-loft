"""What one sweep of the worker did: the piles it registered, the batches it
requeued, ran, and lost.

One value for one pass, so the CLI prints it and a test asserts on it
without capturing output.
"""

from __future__ import annotations

from dataclasses import dataclass

from loft.pipeline.batch_failure import BatchFailure
from loft.records.adoption_result import AdoptionResult


@dataclass(frozen=True)
class SweepReport:
    """One sweep's outcome: the scan area's piles, the queue's batches."""

    adoptions: tuple[AdoptionResult, ...] = ()
    requeued: tuple[str, ...] = ()
    processed: tuple[str, ...] = ()
    failed: tuple[BatchFailure, ...] = ()
