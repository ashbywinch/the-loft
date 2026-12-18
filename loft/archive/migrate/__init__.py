"""The one-shot migration — the four importers in order, and the A7 gate.

TECHSPEC/11 §The order: identities, items/content, imports/review sessions,
then the pipeline (registry, pages, readings, documents). The run is a dry-run
plan first when verifying, then the real import; the gate compares the two
operation lists and checks the store against the old tree."""

from __future__ import annotations

from loft.archive.migrate.migrate import migrate
from loft.archive.migrate.migration_run import MigrationRun
from loft.archive.migrate.verification_inputs import VerificationInputs
from loft.archive.migrate.verify import verify

__all__ = ["MigrationRun", "VerificationInputs", "migrate", "verify"]
