"""verify."""

from __future__ import annotations

from loft.live.migrate.migration_run import MigrationRun
from loft.live.migrate.verification_inputs import VerificationInputs
from loft.live.store import LiveStore
from loft.live.verify import Verification, VerificationReport, tree_digest
from tools.loft_paths import LoftPaths


def verify(store: LiveStore, run: MigrationRun, inputs: VerificationInputs) -> VerificationReport:
    """The A7 gate: counts, versions, bytes, records, sample, rebuild, tree."""
    tree_after = tree_digest(
        (inputs.archive_dir, inputs.workspace / LoftPaths.REGISTRY, inputs.workspace / LoftPaths.WORK)
    )
    return Verification(store, archive_dir=inputs.archive_dir, workspace=inputs.workspace).findings_for(
        dry_operations=inputs.dry_operations,
        executed_operations=run.operations,
        tree_before=inputs.tree_before,
        tree_after=tree_after,
    )
