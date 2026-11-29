"""plan_for."""

from __future__ import annotations

from pathlib import Path

from pipeline.batch_record import BatchRecord
from pipeline.reconcile.plan import Plan
from pipeline.stage_table import EngineView, plan_stages


def plan_for(record: BatchRecord, work_dir: Path) -> Plan:
    """The batch's gap, from the one stage table (never calls a model)."""
    gaps = plan_stages(EngineView.of(record, work_dir))
    return Plan(record.batch_id, tuple(spec.name for spec, _ in gaps), tuple(reason for _, reason in gaps))
