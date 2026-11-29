"""Reconciliation."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Reconciliation:
    """The plan's reconciliation: which segment claimed each rendered word, and
    the problems the claims raised. A perfect answer has no problems; a gap or
    a double is a visible failure, never a silent merge."""

    assignment: dict[int, str]
    problems: list[str]
