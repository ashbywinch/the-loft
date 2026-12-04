"""plan_for."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from pipeline.batch_record import BatchRecord
from pipeline.reconcile.plan import Plan
from pipeline.stage_table import EngineView, StageSpec, plan_stages

if TYPE_CHECKING:
    from loft.live.protocols import StageSurface


def plan_for(record: BatchRecord, work_dir: Path, stages: StageSurface | None = None) -> Plan:
    """The batch's gap, from the one stage table (never calls a model).

    Bound, the stage state is the live rows; unbound, the work tree. A pile
    whose content changed restarts every stage, and its plan says so (the
    reset itself is the run's write, not the plan's)."""
    if record.content_changed:
        return Plan(
            record.batch_id,
            tuple(spec.name for spec in StageSpec.ALL),
            tuple(f"{spec.name}: the pile's content changed — the stage re-runs" for spec in StageSpec.ALL),
        )
    gaps = plan_stages(EngineView.of(record, work_dir, stages))
    return Plan(record.batch_id, tuple(spec.name for spec, _ in gaps), tuple(reason for _, reason in gaps))
