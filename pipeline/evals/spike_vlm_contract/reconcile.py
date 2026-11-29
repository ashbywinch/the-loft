"""reconcile."""

from __future__ import annotations

from pipeline.evals.spike_vlm_contract.reconciliation import Reconciliation
from pipeline.evals.spike_vlm_contract.segment import Segment


def reconcile(answers: list[Segment], universe: int) -> Reconciliation:
    """Every rendered word in exactly one non-rule segment: set equality minus
    the rule ids (the plan's reconciliation)."""
    assignment: dict[int, str] = {}
    problems: list[str] = []
    rule_ids: set[int] = set()
    for answer in answers:
        for word_id in answer.word_ids:
            if answer.type == "rule":
                rule_ids.add(word_id)
                continue
            if word_id in assignment:
                problems.append(f"word {word_id} in both {assignment[word_id]} and {answer.id}")
            else:
                assignment[word_id] = answer.id
    missing = sorted(set(range(1, universe + 1)) - set(assignment) - rule_ids)
    if missing:
        problems.append(f"unassigned words: {missing[:20]}{'...' if len(missing) > 20 else ''}")
    return Reconciliation(assignment, problems)
