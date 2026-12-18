"""plan_for."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from loft.pipeline.reconcile.plan import Plan
from loft.pipeline.stage_table import EngineView, StageSpec, plan_stages
from loft.records.batch_record import BatchRecord

if TYPE_CHECKING:
    from loft.live.protocols import StageSurface


def plan_for(record: BatchRecord, work_dir: Path, stages: StageSurface | None = None) -> Plan:
    """The batch's gap, from the one stage table (never calls a model).

    Bound, the stage state is the live rows; unbound, the work tree."""
    if record.content_changed:
        return restart_plan(record)
    gaps = plan_stages(EngineView.of(record, work_dir, stages))
    return Plan(record.batch_id, tuple(spec.name for spec, _ in gaps), tuple(reason for _, reason in gaps))


def restart_plan(record: BatchRecord) -> Plan:
    """The plan for a pile whose bytes changed: every stage restarts.

    The run's first write is the restart itself (`StageWrites.restart`); a
    read-only plan names the work without doing it, so `--plan` shows what the
    next run will do even before the rows are cleared."""
    return Plan(
        record.batch_id,
        tuple(spec.name for spec in StageSpec.ALL),
        tuple(
            f"{spec.name}: the pile's content changed — the stage restarts from its new image" for spec in StageSpec.ALL
        ),
    )
