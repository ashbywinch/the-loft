"""MigrationRun."""

from __future__ import annotations

from dataclasses import dataclass

from loft.archive.import_identity import IdentityReport
from loft.archive.import_items import ItemReport
from loft.archive.import_pipeline import PipelineReport
from loft.archive.import_reviews import ReviewReport


@dataclass(frozen=True)
class MigrationRun:
    """What one migration pass did — the importers' reports, the review-queue
    operations and the flags."""

    identities: IdentityReport
    items: ItemReport
    reviews: ReviewReport
    pipeline: PipelineReport
    claims: tuple[str, ...] = ()
    dry_run: bool = False

    @property
    def operations(self) -> tuple[str, ...]:
        return tuple(
            [f"identity {operation}" for operation in self.identities.operations]
            + list(self.items.operations)
            + list(self.reviews.operations)
            + list(self.pipeline.operations)
            + list(self.claims)
        )

    @property
    def mismatches(self) -> tuple[str, ...]:
        return self.identities.mismatches + self.items.mismatches + self.reviews.mismatches + self.pipeline.mismatches

    @property
    def counts(self) -> dict[str, int]:
        return {
            f"{prefix}.{key}": value
            for prefix, report in (
                ("identities", self.identities.counts),
                ("items", self.items.counts),
                ("reviews", self.reviews.counts),
                ("pipeline", self.pipeline.counts),
            )
            for key, value in report.items()
        }
