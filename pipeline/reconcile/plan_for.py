"""plan_for."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from pipeline.batch_record import BatchRecord
from pipeline.reconcile.plan import Plan
from pipeline.stage_table import EngineView, plan_stages

if TYPE_CHECKING:
    from loft.live.protocols import StageSurface


def plan_for(record: BatchRecord, work_dir: Path, stages: StageSurface | None = None) -> Plan:
    """The batch's gap, from the one stage table (never calls a model).

    Bound, the stage state is the live rows; unbound, the work tree."""
    gaps = plan_stages(EngineView.of(record, work_dir, stages))
    return Plan(record.batch_id, tuple(spec.name for spec, _ in gaps), tuple(reason for _, reason in gaps))
